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
