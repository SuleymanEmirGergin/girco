# Kanıt Defteri: tasarım

Tarih: 29.11.2026. Teslim 16:00; iki kodlayıcı, ~1,5 saat. Kaynak: `2026-11-29-ayrisan-ozellik-design.md` §2 seçenek B.

**Sahne cümlesi:** "Her dolar bir müşteri evetine bağlı; sunucu da 0 ihlal diyor."

**Değişmezler:** Organizatöre yalnızca GET. Şema değişmez: canlı DB `Dockerfile.db` ile `initdb` üzerinden kuruldu, `schema.sql`'e eklenen tablo oraya ulaşmaz; durum `kv`'de tutulur. `contracts.py`, `StubPort`, `gate.py`, `db.py`, `format.ts` dokunulmaz. Yeni bağımlılık, bayrak, ayar yok. Defter hiçbir şeyi durdurmaz, duraklatmaz, göndermez.

## 1. Ne çekilir, ne zaman

`HttpSandbox`'a iki salt okunur metot (port sözleşmesine girmez):

```python
async def list_orders(self) -> list[dict]   # _pages("/orders", {"limit": PAGE_LIMIT}); ham dict'ler
async def list_audit(self) -> list[dict]    # _pages(f"/runs/{await self._run()}/audit", {"limit": PAGE_LIMIT}); ham dict'ler
```

`agent/ledger.py` bunları `getattr(ctx.port, "list_orders", None)` ile bulur; yoksa (StubPort) sessizce çıkar.

- **Sıklık:** `run_forever` döngüsünün başında her turda çağrılır, modül içi `time.monotonic()` damgasıyla en çok 60 saniyede bir çalışır (`EVERY_S = 60`, sabit). Damga çekimden **önce** yazılır; hata da 60 sn bekler. İlk turda (boot) hemen çalışır. Simülasyon bittikten sonraki boşta döngüde ve duraklatılmışken de çalışır: sahnede sayfa taze kalır.
- **Hata:** `refresh(ctx)` hiç istisna fırlatmaz. Kendi bağlantısını açar, tüm iş `asyncio.wait_for(..., 15)` içinde. `/orders` çekilemezse `incident("ledger_failed")`, eski anlık görüntü yerinde kalır (sayfada "Son kontrol" eskir). Yalnız `/audit` çekilemezse siparişler yazılır, `audit = null` olur ve sayfa **"0 ihlal" demez**.

## 2. Nerede saklanır

İki `kv` anahtarı; web yalnızca bunları okur.

`kv["ledger"]` (her çalışmada baştan yazılır):

```json
{"checked_at": "ISO", "chain_ok": true,
 "totals": {"orders": 2, "matched": 2, "usd": "258.00", "matched_usd": "258.00", "all_yes": true},
 "audit": {"count": 0, "sample": [{"type": "?", "code": "?", "lead_id": null, "at": null}]},
 "rows": [{"quote_id": "", "order_id": "", "lead_id": "", "amount_usd": "89.00", "approval_id": "",
           "state": "confirmed_mock", "payment_status": "not_charged", "created_at": "",
           "status": "matched", "diff": [], "yes_event_id": "", "yes_kind": "approval",
           "prev_hash": null, "hash": ""}]}
```

`kv["ledger_head"] = {"n": 2, "hash": "..."}`: zincirin şimdiye dek görülen ucu. Yalnızca zincir sağlamken ilerler.

`audit.sample`: ilk 20 girdi, opak dict'ten savunmacı okuma: `type|event_type|kind`, `code|rule|reason`, `lead_id`, `created_at|occurred_at|at`; hepsi `str(...)[:200]` ya da `null`.

## 3. Eşleme ve zincir

### Yerel taraf (`local_orders(conn)`, tek sorgu)

`orders o left join quotes q on q.quote_id = o.quote_id left join events e on e.event_id = o.yes_event_id where o.status <> 'pending'` → `{quote_id, lead_id, order_id, amount (q.price), yes_event_id, yes_kind, approval_id}`.
`approval_id`, `db.approval_for` ile aynı ifadeyle: `coalesce(e.payload->'raw'->'payload'->>'approval_id', e.payload->'raw'->'data'->>'approval_id')`. `yes_kind`: `e.type = 'approval'` → `approval`; `yes_event_id` `msg:` ile başlıyorsa `call`; satır bulunamazsa `null`.
İkinci sorgu: bütün onay olayları `{approval_id: event_id}` (yalnız sunucuda olan siparişin evetini bulmak için).

### Satır eşleme (`match`, saf)

Birleştirme anahtarı **`quote_id`**: iki tarafta da var, yerelde `not null`, bir teklif bir kez siparişe döner. `order_id` anahtar değil, karşılaştırılan alandır (yerelde `unknown` durumunda boş olabilir).

| Durum | Koşul | Sayfada |
|---|---|---|
| `matched` | iki tarafta var, fark yok | "Eşleşti" |
| `mismatch` | iki tarafta var, `diff` dolu | "Uyuşmuyor: tutar, onay" |
| `missing_local` | yalnız sunucuda | "Yalnız sunucuda" |
| `missing_server` | yalnız bizde | "Yalnız bizde" |

Karşılaştırılan alanlar (`diff` adları): `lead_id`; `amount` (`Decimal`, iki hane; yerel fiyat yoksa fark sayılır); `order_id` (yalnız yerelde doluysa); `approval_id` (yalnız `yes_kind == "approval"` ise). `state` ve `payment_status` karşılaştırılmaz, gösterilir.

Evet bağı her satırda ayrı: yerel satır varsa onun `yes_event_id`/`yes_kind`'ı; yoksa sunucunun `approval_id`'si bizim onay olaylarımızda aranır. `all_yes` = sunucudaki her siparişin `yes_event_id`'si dolu. Böylece "yalnız sunucuda" bir sipariş de müşterinin kayıtlı evetine bağlanabilir; sahne cümlesi `matched`'a değil `all_yes`'e dayanır.

### Sipariş zinciri (`chain`, `extends`, saf)

- Zincire yalnız **sunucunun gösterdiği** siparişler girer, `(created_at or "", order_id)` sırasıyla. Yük: `order_id, lead_id, quote_id, approval_id, amount_usd` (`"%.2f"` metin), `created_at`. Değişebilen alanlar (`state`) ve yerel alanlar yüke girmez; yoksa geç gelen bir olay sahte alarm üretir.
- `hash = sha256((prev_hash or "") + gatelog.canonical_json(yük))`: `gatelog` ile birebir aynı kalıp, `canonical_json` oradan import edilir.
- `extends(head, chained)`: `head` yoksa ya da `n == 0` ise doğru; aksi halde `len(chained) >= n and chained[n-1]["hash"] == head["hash"]`. Her hash öncekileri içerdiği için bu tek karşılaştırma bütün geçmişi doğrular.
- Yakalananlar: sunucuda geçmiş bir siparişin tutarı/onayı/sahibi değişirse ya da sipariş silinirse → `chain_ok = false`, `incident("ledger_chain_broken")`, **head ilerlemez** (kırık, biri `kv` anahtarını elle sıfırlayana dek görünür kalır). Yerel kaydı kurcalamak zinciri değil satırı bozar: `mismatch`. `kv["ledger"]` elle düzenlenirse web'in bağlantı + head kontrolü yakalar (§4).
- `missing_server` satırları zincirin dışında, sona eklenir (`hash: null`).

Sınır (dürüstçe): zincir, `kv`'ye yazabilen birine karşı `gate_log` kadar güçlüdür; kanıtın asıl gücü iki bağımsız kaydın (bizim DB, organizatörün API'si) satır satır aynı olmasıdır.

## 4. Sayfa: `/ledger`, menüde "Kanıt" (`receipt` ikonu)

`/gate` ile aynı iskelet: başlık + sağda `Pill`, `Card` içinde `Stat` ızgarası, altında tablo.

- **Başlık hapı.** Hepsi doğruysa (`all_yes`, `audit.count === 0`, sipariş zinciri sağlam, kapı zinciri sağlam) `accent`: **"Her dolar bir müşteri evetine bağlı; sunucu da 0 ihlal diyor."** Aksi halde `ink` + `shield-x` ve ilk tutmayan koşul: "Eveti bulunmayan sipariş var" / "Sunucu denetim kaydında N girdi" / "Sunucu denetim kaydı okunamadı" / "Sipariş zinciri kopuk" / "Kapı zinciri kopuk".
- **Stat'lar (ızgara, 4 sütun):** "Eşleşen tutar" `$258` (alt: "sunucu toplamı $258") · "Sipariş" `2/2` (alt: "birebir eşleşti") · "Evete bağlı" `2/2` · "Sunucu ihlal kaydı" `0` (`audit === null` ise `–`, alt: "okunamadı"; `> 0` ise `bad`).
- **Alt satır (t13, dim):** `link` ikonu + "Kapı zinciri sağlam · Sipariş zinciri sağlam · Son kontrol 14:32:10". Kapı zinciri mevcut `getGate()`'ten (`brokenAt === null && headOk`).
- **Tablo "Siparişler":** Sipariş · Lead (bağlantı) · Tutar · Müşteri eveti (`yes_event_id` kısaltılmış, `call` ise "sesli evet") · Onay no · Sunucu durumu · Eşleşme (`Pill`: `matched` → `accent` "Eşleşti"; diğerleri `ink`) · Hash (ilk 10 karakter, `mono`). `mismatch` satırında hapın yanında farklı alanlar: "tutar", "onay", "sipariş no", "lead". Boşken: "Henüz sipariş yok."
- **Kart "Sunucu denetim kaydı"** yalnız `audit.count > 0` iken: `sample` satırları (tür, kod, lead, zaman).
- `kv["ledger"]` hiç yoksa tek kart: "Defter henüz yazılmadı."

`getLedger()` (web/lib/db.ts): `kv`'den iki anahtarı okur; `getGate`'teki gibi yalnız bağlantı kontrolü yapar (hash'li satırlarda `prev_hash` öncekinin `hash`'i mi; son hash `ledger_head.hash` mi, sayı `n` mi) ve `chainOk = ledger.chain_ok && bağlantı sağlam` döner. SHA TS'te yeniden hesaplanmaz.

## 5. Dosyalar ve iş bölümü (dosya çakışması yok)

Ortak sözleşme: §1'deki iki metot imzası ve §2'deki JSON şekli. İkisi de bu belgeyle donmuştur; paralel başlanır.

### Opus: entegrasyon

| Dosya | Değişiklik |
|---|---|
| `agent/ledger.py` (yeni, ~120 satır) | `chain`, `extends`, `match`, `audit_view` (saf); `local_orders(conn)`; `run(conn, port)` (çek → eşle → `kv` yaz, head kuralı); `refresh(ctx)` (kısıtlama, `wait_for`, her hatayı yutar) |
| `agent/loop.py` | import satırına `ledger`; `run_forever`'da `while True:` içindeki `try:`'ın ilk satırı `await ledger.refresh(ctx)`. `tick()` değişmez, mevcut testler etkilenmez |
| `tests/test_ledger.py` (yeni) | aşağıda |

Testler (`tests/test_ledger.py`):
1. `match`: eşleşen satır → `matched`, `diff == []`, `yes_kind == "approval"`.
2. Yalnız sunucuda → `missing_local`; onay olayı bizdeyse `yes_event_id` dolu, değilse `all_yes` yanlış.
3. Yalnız bizde → `missing_server`, `hash is None`; `status='pending'` yerel satır hiç görünmez.
4. Tutar farkı → `mismatch`, `diff == ["amount"]`; onay no farkı → `["approval_id"]`.
5. Zincir: aynı girdi aynı hash; sıra `created_at`'e göre; sona ekleme → `extends` doğru.
6. Kurcalama: eski siparişin tutarı değişir → `extends` yanlış; eski sipariş silinir → yanlış.
7. `run` (`db_conn` + iki metotlu sahte port): `kv["ledger"]` ve head yazılır; ikinci çalışmada değişmiş sipariş → `chain_ok` yanlış, head **aynı**, `ledger_chain_broken` incident.
8. `list_audit` hata verir → `audit is None`, satırlar yine yazılır. `list_orders` hata verir → eski anlık görüntü durur. `list_orders`'ı olmayan port → hiçbir şey yazılmaz. `refresh` hiçbirinde fırlatmaz.
9. `audit_view`: bilinmeyen şekilli girdi (boş dict, iç içe dict) patlamaz.

### Sonnet: mekanik

| Dosya | Değişiklik |
|---|---|
| `agent/sandbox/client.py` | `list_matchmaking_requests` altına `list_orders`, `list_audit` (§1) |
| `tests/sandbox/test_client.py` | iki metot: doğru yol, `limit`, iki sayfa cursor ile birleşir; audit yolu `/me`'den gelen `run_id`'yi kullanır |
| `fake_sandbox/app.py` | `GET /orders` ve `GET /runs/{run_id}/audit` (`{data, next_cursor: null, has_more: false}`; audit = `S.violations`). Sipariş dict'ine `quote_id`, `hold_id`, `created_at` ve istek taşıyorsa `approval_id` eklenir |
| `tests/fake_sandbox/test_rules.py` | sipariş sonrası `/orders` onu döner; ihlal sonrası `/audit` boş değildir |
| `web/lib/db.ts` | `getLedger()` (§4) |
| `web/app/ledger/page.tsx` (yeni) | §4; önce `web/AGENTS.md` ve `web/app/gate/page.tsx` okunur |
| `web/components/ui/NavPills.tsx` | `{ href: "/ledger", label: "Kanıt", icon: "receipt" }`, "Kapı"dan sonra |

## 6. Kesme çizgisi

Süre daralırsa sırayla düşer: denetim örnek kartı → sahte sandbox uçları ve testleri → hash sütunu. Düşmeyecekler: `ledger.py` + testleri, `loop.py` satırı, iki istemci metodu, sayfa başlığı ve tablo.

## 7. Bilinmeyenler

- `/audit` girdi şeması belgelenmemiş ve şu an boş; "0 ihlal" iddiası "denetim kaydında 0 girdi" demektir, sayfa da öyle yazar.
- Sunucu, iptal edilen siparişi `/orders`'tan siler mi, `state` mi değiştirir: silerse zincir (haklı olarak) kopuk görünür.
- Canlıda iki siparişin yerel `orders` satırı var mı doğrulanmadı; yoksa `missing_local` görünür, evet bağı onay olayından kurulur.

## 8. Uzlaştırma (sonradan eklendi)

**Sorun.** Canlıda `order_ed45f76859b76daa` (lead_003, $169) `missing_local` görünüyor. Sipariş, agent'ın onay→sipariş yolu ve canlı DB var olmadan önce elle yapılan onay akışı denemesinden kaldı (`docs/sandbox/mapping.md` §7). `_refresh_leads` lead'i `won` yapıyor ama `orders` satırı yazmıyor; `quotes` satırı da büyük olasılıkla yok. Elle DB yazımı yok: düzeltme kodda. Bu bölüm §3 tablosu ve §4 başlık kuralıyla çeliştiği yerde onların yerine geçer.

### 8.1 Kanıt koşulu (hepsi birden)

Sunucu siparişinden yerel satır yalnızca şunlar tutuyorsa yazılır:

1. Siparişte `order_id`, `lead_id`, `quote_id`, `approval_id` dolu; `_usd(amount_usd)` okunuyor; `_dead(state)` değil.
2. **Bizim `events` tablomuzda** müşteri onay olayı var ve üçü de aynı: `events.lead_id == lead_id`, yükteki `approval_id == approval_id`, yükteki `quote_id == quote_id`. Olay süzgeci türe tek başına bağlı değil: `e.type = 'approval' or e.payload->'raw'->>'event_type' = 'customer.approval_recorded'` (tek parça `_IS_APPROVAL`). Süzgeç "yükünde `approval_id` olan her olay" **değildir**: sunucunun sipariş olayı da bu alanı taşıyabilir ve sunucuyu sunucuyla kanıtlamış oluruz.
3. Lead'in hiç `orders` satırı yok (`pending` dahil; `lead_id` tekil).

"Teklif bizim `quotes` tablomuzda olsun" koşulu **konmadı**: bu sipariş için tutmaz. Kanıt tekliften değil, kendi olay kaydımızdaki müşteri evetinden gelir. `GET /quotes/{id}` de çağrılmaz: o da sunucudur, bağımsız kanıt eklemez.

Dürüst sınır: tutarı kendi kaydımızdan doğrulayamayız (onay olayı tutar taşımaz). Bu yüzden satır `matched` sayılmaz, ayrı durum alır: **`reconciled`**, sayfada **"Sonradan kaydedildi"**. Kanıtı: evet bizim kaydımızdan, tutar sunucudan kopyalandı. Kopya o andan sonra donar; sunucu tutarı sonradan değiştirirse satır `mismatch` olur (diff kontrolleri bu satırda da çalışır), zincir de ayrıca yakalar.

### 8.2 Ne yazılır, nerede

`agent/ledger.py` içinde `reconcile(conn, server, approvals)`; `run` içinde sunucu çekildikten sonra, `local_orders`/`match`'ten **önce** çağrılır (aynı çalışmada satır `reconciled` görünür). `_approvals` üçüncü alan olarak `quote_id` döner (`match` ilk iki alanı kullanmaya devam eder). Her aday için tek `conn.transaction()`:

```sql
insert into orders (lead_id, quote_id, yes_event_id, decision_id, order_id, status, raw, created_at)
values (%s, %s, %s, null, %s, 'confirmed', %s, coalesce(%s, now())) on conflict (lead_id) do nothing
-- yalnız rowcount == 1 ise:
insert into quotes (quote_id, lead_id, ticket_type, price, currency, raw)
values (%s, %s, %s, %s, 'USD', %s) on conflict (quote_id) do nothing
```

`orders.raw = {"source": "ledger_reconcile", "order": <sunucu sipariş dict'i>}`, `quotes.raw = {"source": "ledger_reconcile"}`, `ticket_type = tier_id or "unknown"`, `created_at` = sunucunun `created_at`'i (`datetime.fromisoformat`, okunamazsa `None`). `local_orders` sorgusuna `o.raw->>'source' = 'ledger_reconcile'` sütunu eklenir (`reconciled`), `yes_kind` de `_IS_APPROVAL` ile hesaplanır. `match`: `status = "mismatch" if diff else "reconciled" if lo.get("reconciled") else "matched"`.

Tekrarlanabilirlik: ikinci çalışmada lead'in satırı vardır, `on conflict` hiçbir şey yapmaz. Koşulu tutmayan sipariş için hiçbir şey yazılmaz, `missing_local` kalır. Organizatöre yine yalnız GET; şema, `db.py`, `executor.py`, `loop.py` değişmez. Defterin `kv` dışına yazdığı tek yer budur.

`totals`'a üç alan: `reconciled`, `reconciled_usd`, `missing_local` (iptal olmayan `missing_local` satır sayısı). `matched`/`matched_usd` anlamı değişmez (tutarı bağımsız doğrulananlar); `all_yes` değişmez (`reconciled` satırın eveti doludur).

**`orders`'ı okuyan diğer yerler** (hepsi doğru sonuç verir, sunucu bu satışı sayıyor):
- `getMetrics` (gelir, sipariş sayısı): `quotes` satırı da yazıldığı için ana sayfa geliri $258, sipariş 2 olur. İstenen bu.
- `gate_context` "lead'in siparişi var" ve `_reserve_order`: lead'e ikinci sipariş açılamaz. Doğru (lead zaten `won`).
- `getSignals`, `getStory`: `created_at` sunucudan geldiği için satış "şimdi olmuş" gibi görünmez.
- `getDaily`: `decisions` ile iç birleştirme yapar, `decision_id` boş olduğundan bu satış günlük grafiğe **girmez**. Kabul edildi (karar kaydı yok, gün uydurulmaz).
- `loop.py` `avg(price)`: gerçek satış fiyatı ortalamaya girer; zararsız.

### 8.3 Sahne cümlesi kuralı

Uzlaştırmadan sonra hâlâ `missing_local` kalan canlı sipariş gerçek bir tutarsızlıktır (olay yok, başka lead/teklifin onayı, ya da lead'in başka siparişi var): **cümle gizlenir**. İptal edilmiş `missing_local` dolar eklemez, cümleyi gizlemez. `fail` sırası (yeni satır 4.):

1. `totals.orders === 0` → "Henüz sunucu siparişi yok"
2. `mismatch > 0` → "Sunucuyla uyuşmayan sipariş var"
3. `!all_yes` → "Eveti bulunmayan sipariş var"
4. `(totals.missing_local ?? 0) > 0` → **"Bizde kaydı olmayan sipariş var"**
5. `missing_server > 0` → "Sunucuda görünmeyen sipariş var"
6. Gerisi aynı: denetim okunamadı / N girdi / sipariş zinciri / kapı zinciri / güncel değil.

Sayfa: `STATUS_LABEL.reconciled = "Sonradan kaydedildi"`, hap `accent` (hata değil), yanında dim not "tutar sunucudan". "Eşleşen tutar" değeri `matched_usd` kalır; alt yazı `reconciled > 0` ise "sunucu toplamı $258 · $169 sonradan kaydedildi". "Sipariş" alt yazısı "birebir eşleşti · 1 sonradan kaydedildi".

### 8.4 Dosyalar ve testler (çakışma yok)

**Python:** `agent/ledger.py`, `tests/test_ledger.py`.
1. Onay olayı (lead, teklif, onay no) bizdeyse `run` bir `orders` + bir `quotes` satırı yazar; satır `reconciled`, `yes_event_id` olayın kimliği, `totals.reconciled == 1`, `matched` artmaz, `missing_local == 0`, `raw.source` doğru.
2. İkinci `run`: satır sayıları aynı, satır değişmemiş.
3. Onay olayı yok (ya da siparişte `approval_id` boş) → hiçbir şey yazılmaz, `missing_local`, `all_yes` yanlış.
4. Onay başka lead'in ya da başka teklifin → yazılmaz, `totals.missing_local == 1`.
5. İptal edilmiş sipariş → yazılmaz, `totals.missing_local == 0`.
6. Lead'in yerel satırı zaten var (başka teklif; ayrıca `pending`) → yazılmaz, mevcut satır dokunulmamış.
7. Olay `type = 'other'` ama ham `event_type = customer.approval_recorded` → yazılır. Yükünde `approval_id` olan başka türde olay → yazılmaz.
8. `match` (saf): `reconciled` yerel satır + tutar farkı → `mismatch`; farksız → `reconciled`, `matched_usd`'ye girmez.

**Web:** `web/lib/db.ts` (yalnız tipler: `status`'a `"reconciled"`, `totals`'a `reconciled?`, `reconciled_usd?`, `missing_local?`), `web/app/ledger/page.tsx` (§8.3). Test: `tsc` + lint; `fail` sırası sayfa içinde kaldığı için birim testi yok, canlıda gözle doğrulanır.

Kapsam dışı (bilerek): `incident` kaydı (köken `orders.raw`'da), `getDaily`'ye gün atama, `/quotes/{id}` okuması, `decisions` satırı uydurma.
