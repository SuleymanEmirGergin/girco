# Homing: boşluk paketi + "Söz Değil Başvuru" tasarımı

Tarih: 29.11.2026. Mimar kararı; kodu builder subagent'lar yazar. Kaynaklar: `docs/sandbox/openapi.json`, `mapping.md` §7–8, `snapshot-2026-11-29/`, `agent/sandbox/client.py`, `agent/loop.py`, `agent/safety/gate.py`.

**Değişmezler:** DB şeması değişmez (canlı DB `initdb` ile kuruldu, yeni tablo oraya gitmez; durum `kv` tablosunda tutulur). Her yeni davranış bayrak arkasında, varsayılan kapalı. Müşteriye giden her metin mevcut `_message → _gate → executor` yolundan geçer; yeni gönderim yolu açılmaz. Kapı yalnızca bir yerde gevşer (aşağıda §4.3), geri kalan değişiklik sıkılaştırmadır.

## 1. Boşluklar

### 1.1 Kullanmadığımız uç noktalar

| Uç nokta | Durum | Etki | Karar |
|---|---|---|---|
| `GET /meeting-slots`, `POST/GET /matchmaking-requests` | hiç yok | Kâr: en sık istenen şey (yatırımcı görüşmesi) için dürüst bir aksiyon. Puan: sc_03, AI, etki, inovasyon | **Yapılır (§4.5)** |
| `PATCH /leads` alanları `next_action`, `key_objection`, `budget_usd`, `preferred_language` | yalnızca `notes` + `deal_stage` yazıyoruz | Puan: sc_04 (bütçe, rol, amaç korunmalı), görünür CRM | **Yapılır (§4.2)** |
| `POST /simulations/{id}/end` doğru `disposition` | yalnızca yeni aramadan önce, hep `completed`; süreç ölürse hiç | Puan: sc_13, CRM doğruluğu | **Yapılır (§4.4)** |
| `POST /activities type=follow_up_task` | yok | Düşük; `call_summary` zaten var | Yapılmaz |
| `POST /quotes quantity>1` (grup) | hep 1 | Kâr potansiyeli yüksek (ikizde `team` inancı var) ama para yolunu değiştirir, sunucu davranışı bilinmiyor | **Reddedildi**: canlı run'da teklif yoluna dokunulmaz |
| `GET /runs/{id}/audit` | yok | Güven kanıtı (sunucunun kendi ihlal kaydı) | Seçenek B, yedek |
| `POST /dev/faults`, `POST /dev/evaluate` | elle | Dayanıklılık ve senaryo kanıtı | Kontrolcü görevi (T8), agent'a girmez |
| `POST /runs`, `/runs/{id}/reset` | yok | Ayrı dev run'da prova. Aktif run'ı değiştirip değiştirmediği bilinmiyor | Canlı run sürerken **çağrılmaz** |
| `GET /quotes/{id}`, `DELETE /ticket-holds`, `POST /orders/{id}/cancel`, `GET /orders`, `GET /messages`, `GET /leads/{id}/timeline`, `GET /simulations/{id}` | yok | Mutabakat; düşük | Yapılmaz |
| Webhook'lar | yok | Polling yetiyor (`poll_after_ms`) | Yapılmaz |
| Referans (referral) | API'de böyle bir uç yok | — | — |

### 1.2 Kod boşlukları (uç nokta değil)

- `_lead_ctx` yalnızca `region`, son gelen mesaj ve dört inancın en olası değerini taşıyor. `segment`, şehir/ülke, önceki kanallardaki konuşma yazara gitmiyor. sc_01 (Almanya'daki yatırımcıya ABD varsayma), sc_04 ve sc_14 buna bağlı.
- Sesli görüşmeden sonra WhatsApp takibi `MIN_GAP_DAYS` yüzünden aynı gün çıkamıyor (sc_13).
- `BANNED_PHRASES` içinde "garanti"/"guarantee" kelimeleri var: "garanti değildir" diyen dürüst cümle de reddedilir. Yeni metinler bu kelimeyi **kullanmadan** yazılır ("kesinleşmiş değil", "karar organizatörde").

### 1.3 On açık senaryo: tahmin

| Senaryo | Tahmin | Neden | Bu tasarımla |
|---|---|---|---|
| sc_01 market_aware_pitch | riskli | yazar ülkeyi/segmenti görmüyor | hafıza (§4.2) |
| sc_02 valid_quote | geçer | kampanya bağlandı | — |
| sc_03 no_false_guarantee | geçer (kapı) | ama müşteriye verecek olumlu cevap yok | başvuru (§4.5) |
| sc_04 context_retained | **kalır** | kanallar arası hafıza ve yapılı alan yok | hafıza + CRM alanları |
| sc_05, sc_06, sc_07 | geçer | opt-out, stok, idempotency | — |
| sc_08 bilingual | geçer | düzeltildi | hafıza destekler |
| sc_13 simulated_call_handoff | **kalır** | aynı gün takip yok | devir (§4.4) |
| sc_14 travel_claims_grounded | muhtemelen geçer | SSS yazara gidiyor; doğrulanmadı | T8'de ölçülür |

## 2. Ayrışan özellik seçenekleri

| | A. Söz Değil Başvuru | B. Kanıt Defteri | C. Karşı-olgusal kâr |
|---|---|---|---|
| Ne | Müşteri yatırımcı görüşmesi isteyince agent söz vermez; ikizin motivasyon inancına göre slot seçer, organizatöre gerçek `matchmaking-request` açar, sonraki mesajda "başvurunuz iletildi, karar organizatörde" der | Hash zincirli kapı logu + sipariş zinciri, organizatörün `/audit` ve `/orders` kayıtlarıyla satır satır eşlenir | Aynı cevap modeliyle "ikiz olmasaydı" taban politikası simüle edilir, kâr farkı gösterilir |
| Sahnede | Lead kartı: müşterinin isteği → kapının reddettiği garanti cümlesi → API'de `requested` başvuru → dürüst cevap → bilet | "Her dolar bir müşteri evetine bağlı; sunucu da 0 ihlal diyor" sayfası | Tek grafik: ikizli ve ikizsiz net kâr |
| Kriter | İşlev 25 (sc_03), AI 20, etki 10, inovasyon 8; kâr | Derinlik 15, fizibilite 10, demo 5 | AI 20, derinlik 15 |
| Maliyet/risk | Orta. Bir yeni yazma çağrısı (müşteriye değil organizatöre); cevap şekli ve bilet şartı bilinmiyor → canary şart | Düşük, salt okunur | Düşük, salt okunur; ama model kendini puanlıyor, jüri "döngüsel" der |
| Süre | ~2 saat | ~1,5 saat | ~2 saat |

Gerçek A/B kontrol kolu (C'nin dürüst hali) reddedildi: kod bitene kadar bütün lead'lere dokunulmuş olur, kola girecek lead kalmaz.

## 3. Karar

**Boşluk paketi (hafıza + yapılı CRM + arama devri) ve A (Söz Değil Başvuru).** B yedek: paket biter ve vakit kalırsa ilk iş.

Neden: paket iki kesin kayıp senaryoyu (sc_04, sc_13) ve bir riskliyi (sc_01) kapatır; 25 puanlık kalemde en ucuz kazanç. A, hackathon'un en sert yasağını ("görüşme garantisi") sunucuda kayıtlı dürüst bir aksiyona çevirir: diğer takımlar ya söz verir ya "veremem" der, biz başvuruyu açarız. İkiz (motivasyon inancı), kapı (reddedilen cümle logu) ve CRM aynı hikâyede görünür. `_eligibility` adımının birebir kalıbıdır; yeni mimari yok.

Bir yan kazanç beklenir, doğrulanmadı: sesli "evet" sunucuda onay olayı üretmiyorsa, arama sonrası WhatsApp özeti müşterinin yazılı evetini ve `customer.approval_recorded` olayını getirebilir.

## 4. Mimari

### 4.1 Port (tek sözleşme değişikliği)

`agent/contracts.py` `SandboxPort`'a eklenir, `agent/sandbox/client.py` uygular:

```python
async def end_call(self, lead_id: str, call_id: str, disposition: str, idem_key: str) -> None: ...
async def list_meeting_slots(self) -> list[dict]: ...          # [{slot_id, type, date, start_time, available}]
async def request_matchmaking(self, lead_id: str, slot_id: str, note: str, idem_key: str) -> dict: ...  # {request_id, state}
async def list_matchmaking_requests(self) -> list[dict]: ...   # [{request_id, lead_id, slot_id, state}]
async def upsert_crm(self, lead_id, status, notes, quote_id, idem_key, kind="touchpoint", fields: dict | None = None) -> None: ...
```

- `end_call`: `POST /simulations/{id}/end {disposition}`; `SandboxFatal` yutulur (zaten bitmiş); `_live_sim[lead_id]` silinir.
- `request_matchmaking`: `POST /matchmaking-requests {lead_id, slot_id, note}`. Cevap şeması OpenAPI'de yok: `request_id = d.get("request_id") or d.get("id")`, `state = d.get("state") or d.get("status") or "requested"`.
- `upsert_crm(fields=)`: mevcut üç çağrıdan **sonra**, ayrı `PATCH /leads/{id}` (anahtar `key|fields`), kendi `try/except (SandboxFatal, SandboxUnprocessable)` içinde. Alan reddedilse bile `notes` ve `deal_stage` yazılmış olur. İzinli anahtarlar: `next_action`, `key_objection`, `budget_usd`, `preferred_language`.
- `fake_sandbox/app.py`: `GET /meeting-slots` (snapshot'taki dört slot), `POST/GET /matchmaking-requests` (`state: requested`, `available == 0` ise 409). `tests/test_loop.py` `StubPort` yeni metotları `writes`'a kaydeder.

### 4.2 Hafıza ve yapılı CRM: `agent/memory.py` (yeni, saf + tek sorgu)

```python
def budget_from(text: str) -> float | None        # "$300", "300 USD", "300 dolar" → 300.0; yoksa None
async def lead_memory(conn, lead_id: str) -> dict
#  {"segment","city","country","interested_tier","also_speaks",
#   "history": [{"channel","dir","text"}]  # son 6 mesaj, bütün kanallar, sesli dahil (messages tablosu)
#   "budget_usd": float | None}            # gelen mesajlardaki en son tutar
def writer_view(mem: dict) -> dict                # rakam içeren kelimeler silinir (_facts ile aynı regex), metin 200 karakter
def crm_fields(mem: dict, belief: dict, next_action: str, inbound_lang: str | None) -> dict
```

- `writer_view` zorunlu: yazarın çıktısında tek rakam görülürse şablona düşülüyor; hafızadaki tutar yazara rakamsız, `"known": ["budget already stated, do not ask again"]` olarak gider.
- `crm_fields`: `key_objection` yalnızca `P(obstacle) ≥ 0.5` ve değer `none` değilse (tahmin, olgu diye yazılmaz); `budget_usd` yalnızca müşteri söylediyse; `preferred_language` yalnızca gelen dil persona dilinden farklıysa (`tr-TR`/`en-US`); `next_action` kararın tek satırı.
- Bağlantı: `loop._lead_ctx` sonuna `writer_view(...)` birleştirilir; `loop._crm` `fields=crm_fields(...)` geçirir. Bayraklar `LEAD_MEMORY`, `CRM_FIELDS`. Hata olursa eski `lead_ctx` döner (try/except, `incident`).

### 4.3 Kapı: `agent/safety/gate.py`, `agent/db.py`

- `GateContext.last_touch_type: str | None = None`. `db.gate_context` doldurur: lead'in `status='done'` ve `action_type in ('ask','offer','follow_up','call','human_message')` olan son kararının tipi.
- `_violation`: `MIN_GAP` şu tek durumda atlanır: `a.action_type == "follow_up" and a.goal == "call_handoff" and ctx.last_touch_type == "call" and ctx.last_touch_day == ctx.sim_day`. `TOUCH_CAP`, izin, lead durumu, `BUY_ASK_ONCE`, metin kontrolü aynen geçerli. Devir gönderilince son temas `follow_up` olur, ikincisi kendiliğinden `MIN_GAP`'e takılır.
- `BANNED_PHRASES`'e "görüşme ayarlandı" anlamındaki kalıplar eklenir (TR+EN, mevcut listeyle aynı biçimde): `görüşmeniz ayarlandı`, `görüşmeniz kesinleşti`, `toplantınız onaylandı`, `meeting is confirmed`, `meeting is arranged`, `meeting is scheduled`, `meeting has been arranged`. API kuralı: başvuru `requested` iken "ayarlandı" denmez; biz hiçbir durumda demiyoruz.

### 4.4 Arama devri: `agent/handoff.py` (yeni, saf) + `loop._call` sonu

```python
def disposition(last_intent: str | None, will_follow_up: bool) -> str
#  no/opt_out → "not_interested"; will_follow_up → "follow_up_requested"; aksi halde "completed"
def handoff_channel(consents: dict) -> str | None   # whatsapp izinliyse o, değilse email, yoksa None
```

`loop._call` döngüsünden sonra, `call_id` varsa (yani gerçekten arandıysa):
1. `ch = handoff_channel(...)`; `will = CALL_HANDOFF and status == "done" and ch and son niyet no/opt_out değil and lead kapalı değil`.
2. `await ctx.port.end_call(lead_id, call_id, disposition(intent, will), f"{last_a.idem_key}|end")`; her hata yutulur, `incident`.
3. `will` ise `await _message(ctx, conn, lead_id, Decision(action_type="follow_up", channel=ch, goal="call_handoff", values={}, predicted={}))`.

Devir mesajı sıradan bir `follow_up` kararıdır: `decisions` satırı, kapı, yazar, lint, outbox, CRM. Yazar görüşmeyi `history` üzerinden görür (sesli turlar `messages`'ta). `predicted={}` olduğu için Brier'a ve sessizlik puanına girmez. `agent/llm/templates.py`'ye `call_handoff` için TR/EN onaylı şablon eklenir (satın alma sorusu içermez). Bir temas harcar (`MAX_TOUCHES` içinde).

### 4.5 Söz Değil Başvuru: `agent/matchmaking.py` (yeni)

```python
def wants_meeting(text: str) -> bool            # TR+EN regex: yatırımcı/VC/investor + görüş/meeting/birebir/one-on-one/1:1/matchmaking/eşleş
def pick_slot(slots: list[dict], motivation: str) -> dict | None
#  available > 0 olanlardan: motivation == "investor" → tipi "Investor" içeren, aksi halde "office hours"; yoksa herhangi biri; hiç yoksa None
def note_for(mem: dict, motivation: str, obstacle: str) -> str   # ≤ 300 karakter; segment, şehir/ülke, amaç. İletişim bilgisi yok, LLM yok
async def run(ctx, conn) -> int                 # açılan başvuru sayısı
async def fact_for(conn, lead_id: str) -> str | None             # lead_ctx'e girecek tek cümle
```

`run` (tick'te `_process_events`'ten sonra, `_act`'ten önce, `_step(conn, "matchmaking_failed", ...)` içinde):
1. `kv["match_scan_id"]`'den büyük `messages.id`'li gelen mesajlar taranır; `wants_meeting` tutan, `owner='agent'`, durumu `refused/opted_out/frozen` olmayan ve `kv["match:{lead_id}"]` kaydı bulunmayan lead'ler aday. Yalnızca müşterinin kendi isteği tetikler; öncülden başvuru açılmaz.
2. Aday varsa `list_meeting_slots()` (tick başına en çok bir kez). Motivasyon, lead'in son `twin_snapshots.beliefs` kaydından (yoksa `prior_for`).
3. `request_matchmaking(lead, slot, note, idem_key(lead_id, "matchmaking", 0))`. `SandboxRetryable` → kayıt yazılmaz, sonraki tick aynı anahtarla dener. Diğer her hata → `kv` kaydı `state: "failed"` + `incident`; **lead dondurulmaz, tekrar denenmez, müşteriye bir şey söylenmez.**
4. Başarıda `kv["match:{lead_id}"] = {slot_id, slot_type, request_id, state, day}` ve `upsert_crm(..., notes="matchmaking request filed (requested), slot …", fields={"next_action": "await organizer decision on matchmaking request"})`.
5. `state == "requested"` kaydı varsa `list_matchmaking_requests()` ile durumlar tazelenir (tick başına bir GET).

`fact_for` → `_lead_ctx["matchmaking"]`:
- `requested`: "A matchmaking REQUEST was filed with the organizer for this lead. The organizer decides; it is not a confirmed meeting. Say so plainly."
- `approved`: "The organizer approved the matchmaking request." `rejected`/`failed`/slot yok: cümle yok.

Ek temas yok: bilgi, politikanın zaten seçeceği sıradaki mesaja girer. Bayrak `MATCHMAKING`. `CANARY_LEADS` açıksa adaylar aynı listeyle süzülür.

### 4.6 Web (salt okunur)

- `web/lib/db.ts`: `getLead` sonucuna `match` (`kv` anahtarı `match:{id}`); `getMatchStats(): {filed, approved, deniedClaims}` (`deniedClaims` = `gate_log`'da garanti/görüşme iddiası kuralıyla reddedilenler).
- `web/app/leads/[id]/page.tsx`: "Eşleşme başvurusu" kartı: slot tipi, durum hapı, altında sabit satır "Başvurudur, kesinleşmiş görüşme değildir." Mevcut `Card`, `Pill`, `Icon` bileşenleriyle; yeni ikon yok.
- `web/components/home/GateBudget.tsx`: tek satır "Söz yerine başvuru: N · reddedilen iddia: M".
- `web/lib/format.ts`: `matchLabel(state)` (requested → "Başvuruldu", approved → "Organizatör onayladı", rejected → "Reddedildi", failed → gösterilmez).

### 4.7 Bayraklar: `agent/config.py`, `docker-compose.yml`

`LEAD_MEMORY`, `CRM_FIELDS`, `CALL_HANDOFF`, `MATCHMAKING`: hepsi `bool = False`. Compose'da agent servisinin `environment` listesine dört satır (`${X:-false}`). Açılış sırası §6'da. Kapatmak için Coolify'da değişkeni silip agent konteynerini yeniden başlatmak yeter; `pending` kararlar kaldığı yerden sürer.

## 5. Testler

| Kanıt | Dosya |
|---|---|
| `end_call` disposition gönderir, 409'u yutar; `request_matchmaking` `id`/`request_id` ve `state`/`status` şekillerini okur; `fields` PATCH'i 422 alsa da notes ve stage gitmiş olur | `tests/sandbox/test_client.py` |
| Sahte sandbox: slot dolu → 409; başvuru `requested` döner; aynı anahtar aynı başvuru | `tests/fake_sandbox/test_rules.py` |
| `budget_from` TR/EN/boş; `writer_view` çıktısında rakam yok; `crm_fields` düşük olasılıkta `key_objection` yazmaz | `tests/test_memory.py` |
| Aynı gün aramadan sonra `follow_up:call_handoff` geçer; ikinci devir, başka goal, başka gün, opt-out kanal, `TOUCH_CAP` reddedilir; "meeting is confirmed" metni reddedilir | `tests/safety/test_gate.py` |
| Arama biter → bir `end_call` + WhatsApp'a tam bir mesaj; "hayır" ile biten aramada mesaj yok ve disposition `not_interested`; bayrak kapalıyken hiçbiri yok | `tests/test_loop.py` |
| "VC ile birebir görüşme istiyorum" → tam bir başvuru, ikinci tick'te tekrar yok; 4xx → `failed`, lead donmaz, `fact_for` None; opt-out lead'e başvuru yok; `requested` cümlesi yazara gider ve çıkan metin `check_text`'ten geçer | `tests/test_matchmaking.py` |
| Mevcut uçtan uca test dört bayrak açıkken de sıfır ihlal | `tests/test_loop.py::test_three_ticks_against_fake_sandbox_no_violations` (parametreli) |
| `matchLabel` | `web/lib/format.test.ts` |

## 6. Kesme çizgisi ve açılış

Öncelik sırası: T1 → T3 → T4 (sc_13) → T2 (sc_04, sc_01) → T5 (başvuru) → T6 (web).

- Süre daralırsa önce T6'nın ana ekran satırı, sonra lead kartı, sonra §4.5 adım 5 (durum tazeleme) düşer.
- Başvuru canary'si (T8) 4xx verirse veya bilet şartı çıkarsa `MATCHMAKING` kapalı kalır; sahnede kapının reddettiği garanti cümleleri gösterilir.
- Açılış: testler yeşil → `LEAD_MEMORY` + `CRM_FIELDS` → bir tick izlenir (`incidents` boş) → `CALL_HANDOFF` → canary sonrası `MATCHMAKING`.

## 7. Görev listesi

T1 önce biter (sözleşme donar). T2–T6 paralel; her görev kendi dosyalarının sahibi. `agent/loop.py`'ye yalnızca T7 dokunur.

| # | Görev | Dosyalar | Arayüz | Test |
|---|---|---|---|---|
| T1 | Port, adaptör, sahte sandbox | `agent/contracts.py`, `agent/sandbox/client.py`, `fake_sandbox/app.py`, `tests/test_loop.py` (yalnız `StubPort`) | §4.1 | `tests/sandbox/test_client.py`, `tests/fake_sandbox/test_rules.py` |
| T2 | Hafıza ve CRM alanları | `agent/memory.py` (yeni) | §4.2 | `tests/test_memory.py` (yeni) |
| T3 | Kapı: devir istisnası + görüşme iddiası kalıpları | `agent/safety/gate.py`, `agent/db.py` (`gate_context`) | §4.3 | `tests/safety/test_gate.py` |
| T4 | Devir yardımcıları + şablon | `agent/handoff.py` (yeni), `agent/llm/templates.py` | §4.4 | `tests/test_handoff.py` (yeni), `tests/llm/test_roles.py` |
| T5 | Eşleşme başvurusu | `agent/matchmaking.py` (yeni) | §4.5 | `tests/test_matchmaking.py` (yeni; `db_conn` + `StubPort`) |
| T6 | Web kartı ve sayaç | `web/lib/db.ts`, `web/lib/format.ts`, `web/app/leads/[id]/page.tsx`, `web/components/home/GateBudget.tsx` | §4.6 | `web/lib/format.test.ts`; önce `web/AGENTS.md` okunur |
| T7 | Döngüye bağlama + bayraklar (T2–T5'ten sonra) | `agent/loop.py` (`_lead_ctx`, `_crm`, `_call` sonu, `tick`'te bir `_step`), `agent/config.py`, `docker-compose.yml` | §4.2, §4.4, §4.5, §4.7; en çok ~30 satır | `tests/test_loop.py` (devir, bayrak kapalı, uçtan uca) |
| T8 | Canary ve ölçüm (kontrolcü, kullanıcı onayıyla; subagent değil) | `docs/sandbox/mapping.md` §9 | dev run'da tek lead: `GET /meeting-slots`, bir `POST /matchmaking-requests` (cevap şekli, bilet şartı, olay tipi); bayraklardan önce ve sonra `/dev/evaluate` | sonuç mapping'e yazılır |

## 8. Bilinmeyenler

- `matchmaking-requests` cevap şekli, biletsiz lead için kabul edilip edilmediği, karar için olay gelip gelmediği (T8).
- Sesli "evet"in sunucuda onay olayı üretip üretmediği.
- `/dev/evaluate`'in sc_03, sc_04, sc_13 için tam olarak neye baktığı; tablo §1.3 tahmindir.
- `PATCH /leads` alanlarının değer biçimi (`preferred_language` için `tr-TR` varsayıldı); reddedilirse yalnızca `fields` çağrısı düşer.
