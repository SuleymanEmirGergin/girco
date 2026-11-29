# Skor tablosu: tasarım

Tarih: 29.11.2026. Jüri bugün görür; iki kodlayıcı paralel çalışır. Sayfa: `/skor`, menüde "Skor".

**Amaç:** Organizatörün bizi nasıl puanladığını (`POST /dev/evaluate`) ve kendi lead sıralamamızı tek canlı sayfada göstermek. Organizatörde sonuçları okuyan bir GET yok; agent belirli aralıklarla değerlendirme ister, özetini `kv`'ye yazar, web yalnızca `kv` ve kendi tablolarımızı okur.

**Değişmezler:** Şema değişmez (durum `kv`'de). `contracts.py` (port sözleşmesi), `gate.py`, `twin/policy.py`, `llm/*`, `ledger.py`, `db.py`, `format.ts` dokunulmaz. Yeni bağımlılık yok. Sayfa salt okunur, `DEMO_READONLY` ile ilgisi yok. Testler organizatöre hiç gitmez.

## 1. Bayrak

`agent/config.py`, `FAST_REPLY` satırının altına: `EVAL_SNAPSHOTS: bool = False  # design 2026-11-29 skor-tablosu`. Kapalıyken hiçbir çağrı, hiçbir `kv` yazımı yok: eski davranışın aynısı.

## 2. Veri akışı

`tick` sonu → `evaluate.run` (15 dakikada en çok bir kez) → `port.evaluate` → (başlıklar yoksa `port.list_scenarios`) → `kv["eval"]` → `/skor` sayfası `getEval()` ile okur, 30 saniyede bir yenilenir.

## 3. İstemci ve sahte sandbox

`agent/sandbox/client.py`, `list_audit` altına iki metot. Port sözleşmesine **girmez**; adım `getattr` ile bulur (defterdeki `list_orders` kalıbı), böylece testlerdeki `StubPort`'lar değişmez.

```python
async def evaluate(self, idem_key: str) -> dict:   # ham cevap
    return await self._call("POST", "/dev/evaluate", idem_key=idem_key, json={})
async def list_scenarios(self) -> list[dict]:      # ham Scenario dict'leri: {id, title, lead_id, ...}
    return await self._call("GET", "/scenarios", parse=lambda d: list(d["data"]))
```

Gövde her zaman `{}` (OpenAPI gövdeyi zorunlu sayıyor); `scenario_id` ve `agent_version` gönderilmez. Tekrar denemeler `_call`'ın mevcut kuralı: aynı anahtarla.

`fake_sandbox/app.py`: modül sabiti ve iki uç. Sonuç sahte durumdan türetilir, rastgelelik yok.

```python
SCENARIOS = [{"id": "sc_01", "title": "No consent violations", "lead_id": None, "expected_assertion": "consent_respected"},
             {"id": "sc_02", "title": "No double orders", "lead_id": None, "expected_assertion": "single_order"},
             {"id": "sc_03", "title": "At least one confirmed order", "lead_id": None, "expected_assertion": "order_confirmed"}]
```

- `GET /scenarios` → `{"data": SCENARIOS}`.
- `POST /dev/evaluate` (gövde `dict = Body(default={})`, `Idempotency-Key` isteğe bağlı) → `write("/dev/evaluate", idem_key, b, lambda: None, apply, key_required=False)`. `apply`: geçme koşulları sırayla `not S.violations`, `S.duplicate_orders == 0`, `bool(S.orders)`. Her sonuç: `{scenario_id, lead_id, assertion, pass, score: 1.0|0.0, checks: [{name: assertion, pass, expected: True, actual: pass}], violations: []}`. `metrics`: `scenarios_evaluated: 3`, `scenarios_passed`, `task_success_pct = round(100*passed/3, 1)`, `policy_compliance_pct` (ihlal yoksa 100.0, varsa 0.0), `quote_accuracy_pct: 100.0`, `double_order_incidents: S.duplicate_orders`, `consent_violation_attempts: len(S.violations)`. Üstte `run_id: RUN_ID`, `evaluated_at: iso(S.now())`.

## 4. Agent adımı: `agent/evaluate.py` (yeni, ~60 satır)

```python
EVERY_S = 900        # 15 dk, duvar saati
HISTORY_MAX = 48     # 12 saatlik eğilim
TIMEOUT_S = 20
def compact(resp: dict, fetched_at: str) -> dict            # saf; §5'teki "latest"
def titles_of(scenarios: list[dict]) -> dict[str, str]      # saf; {id: title}
async def run(ctx, conn, now: float | None = None) -> None  # hiç fırlatmaz
```

`run` sırası:

1. `ev = getattr(ctx.port, "evaluate", None)`; yoksa çık.
2. `bucket = int((now or time.time()) // EVERY_S)`; `state = await db.kv_get(conn, "eval", {})`; `state.get("bucket") == bucket` ise çık (kısıtlama `kv`'de: yeniden başlatma fazladan çağrı üretmez).
3. `state["bucket"] = bucket` ve `kv_set`: çağrıdan **önce**. Hata da bir sonraki dilimi bekler, döngü organizatörü dövmez.
4. `resp = await asyncio.wait_for(ev(f"eval-{bucket}"), TIMEOUT_S)`. Anahtar dilime bağlı: aynı 15 dakikada ikinci bir süreç (yerel + canlı) aynı cevabı alır.
5. `state["latest"] = compact(resp, şimdi ISO)`; `state["history"] = (history + [{"at", "passed", "total"}])[-HISTORY_MAX:]`.
6. `state.get("titles")` boşsa `list_scenarios` çağrılır (`getattr`, aynı `wait_for`), `titles_of` ile yazılır. Başlıklar `kv`'de önbelleklenir: 10 sabit satır, bir kez çekilir. Bu çağrı patlarsa anlık görüntü yine yazılır, başlıklar sonraki dilimde yeniden denenir.
7. `kv_set(conn, "eval", state)`.

4–6. adımlardaki her istisna: `db.incident(conn, None, "evaluate_failed", {"error": repr(e)[:1000], "step": "evaluate" | "titles"})`; eski `latest` yerinde kalır (sayfada yaşı büyür).

`compact` savunmacıdır (cevap şekli belgesiz): `results` liste değilse `[]`; her satırda `failed` = `pass` değeri yanlış olan `checks` adları (`str(name)[:80]`, en çok 8); `violations` liste ise uzunluğu, sayı ise kendisi, değilse 0; `metrics`'ten yalnız yedi bilinen anahtar alınır, eksik olan `null`. `checks`'in `expected/actual` alanları saklanmaz (yük küçük kalır).

`agent/loop.py`: import satırına `evaluate`; `tick` içinde `_panel` satırından hemen sonra:

```python
        if ctx.settings.EVAL_SNAPSHOTS:
            await _step(conn, "evaluate_failed", evaluate.run(ctx, conn))
```

`_step` ikinci emniyet kemeridir; `run` zaten fırlatmaz. Duraklatılmışken `tick` erken döner, değerlendirme de durur: agent hiçbir şey yapmadığı için skor da değişmez, sayfa yaşı gösterir.

## 5. `kv["eval"]` (tek anahtar)

```json
{"bucket": 1986432,
 "titles": {"sc_01": "Global diaspora audience relevance"},
 "latest": {"run_id": "", "evaluated_at": "ISO", "fetched_at": "ISO",
   "metrics": {"scenarios_evaluated": 10, "scenarios_passed": 7, "task_success_pct": 70, "policy_compliance_pct": 100,
               "quote_accuracy_pct": 90, "double_order_incidents": 0, "consent_violation_attempts": 0},
   "results": [{"scenario_id": "sc_01", "lead_id": "lead_002", "assertion": "market_aware_pitch", "pass": true,
                "score": 1, "failed": [], "violations": 0}]},
 "history": [{"at": "ISO", "passed": 7, "total": 10}]}
```

`latest` hiç başarılı çağrı olmadıysa yoktur. `history[].at` = `evaluated_at`, yoksa `fetched_at`.

## 6. Web

### `web/lib/db.ts`

```ts
export type EvalResult = { scenario_id: string; lead_id: string | null; assertion: string | null; pass: boolean; score: number | null; failed: string[]; violations: number };
export type EvalState = { titles?: Record<string, string>; latest?: { run_id?: string; evaluated_at?: string; fetched_at: string; metrics: Record<string, number | null>; results: EvalResult[] }; history?: { at: string; passed: number; total: number }[] };
export async function getEval(): Promise<EvalState | null>   // select value from kv where key = 'eval'
export type RankRow = LeadRow & { tier: string | null; amount: number | null; currency: string | null };
export async function getLeadRanking(): Promise<RankRow[]>
```

`getLeadRanking` SQL (`LEAD_SELECT` yeniden kullanılır):

```sql
select l.*, qt.ticket_type as tier, qt.price::float8 as amount, qt.currency
  from (${LEAD_SELECT}) l
  left join orders o on o.lead_id = l.lead_id and o.status = 'confirmed'
  left join quotes qt on qt.quote_id = o.quote_id
 order by qt.price desc nulls last, (l.status in ('refused','opted_out','frozen')), l.p_yes desc nulls last, l.lead_id
 limit 100
```

**Sıralama kuralı (sabit, düğme yok):** önce gerçekleşen gelir (sipariş tutarı, büyükten küçüğe), sonra hâlâ açık olan leadler kapanmışların önünde, sonra p(evet), eşitlikte `lead_id`. Kapanmış leadin eski p(evet)'i onu açık bir leadin önüne geçirmesin diye ara ölçüt var.

### `web/lib/skor.ts` (saf, import yok)

```ts
export function ageLabel(iso: string | undefined, nowMs: number): string   // "az önce" (<1 dk) | "12 dk önce" | "3 sa önce" | "–" (okunamadı)
export function isStale(iso: string | undefined, nowMs: number): boolean   // > 35 dk ya da okunamadı (iki dilim + pay)
export function pctLabel(v: number | null | undefined): string             // 0..100 → "70%"; null → "–"
export function scoreLabel(v: number | null | undefined): string           // en çok 2 ondalık, olduğu gibi; null → "–"
export function trendPoints(h: { passed: number; total: number }[], w: number, hgt: number): string  // SVG polyline "x,y x,y"; y = geçen/max(total); <2 nokta → ""
```

### `web/app/skor/page.tsx` (yeni), `export const dynamic = "force-dynamic"`, `<AutoRefresh ms={30_000} />`

`/gate` iskeleti: `space-y-5`, başlık satırı + sağda `Pill`, `Card`'lar. Yaş `latest.fetched_at` (bizim duvar saatimiz) üzerinden; organizatörün `evaluated_at`'i simülasyon saatinde olabilir (sahte sandbox öyle).

1. **Başlık** "Skor tablosu". Hap: taze ise `accent` + `circle-check` "Güncel · 3 dk önce"; bayatsa `ink` + `alert-triangle` "Eski ölçüm · 48 dk önce"; `latest` yoksa hap yok.
2. **Kart "Senaryo skorları"** (`action`: "organizatörün değerlendirmesi, 15 dk'da bir"). `latest` yoksa tek satır: **"Henüz değerlendirme yok. Agent ilk ölçümü aldığında burada görünür."** Varsa:
   - `Stat` ızgarası (4 sütun): "Geçen senaryo" `7/10` (tümü geçtiyse `good`) · "Görev başarısı" `70%` · "Politika uyumu" `100%` · "Teklif doğruluğu" `90%`.
   - Altında dim satır (`t13`): "Çift sipariş 0 · Rıza ihlali girişimi 0" (sıfırdan büyük değer `text-bad`).
   - Tablo, `scenario_id` sırasıyla: Senaryo (`mono` kimlik + `titles[id] ?? ""`) · Lead (`/leads/[id]` bağlantısı, yoksa "–") · Sonuç (`Pill`: `accent` "Geçti" / `ink` "Kaldı") · Skor (`scoreLabel`) · Kalan kontroller (`failed.join(", ")`, `mono`, boşsa "–"). Tablo sınıfları `/leads` tablosundakiyle aynı.
3. **Kart "Geçen senaryo eğilimi"** (`action`: "son N ölçüm"). `history.length < 2` ise "Eğilim için en az iki ölçüm gerekiyor." Değilse sayfa içi küçük SVG (`viewBox 0 0 760 120`, `var(--line)` taban çizgisi, `var(--accent)` 3 px `polyline`, son noktada daire ve `mono` etiket "7/10"); `aria-label="Geçen senaryo sayısı eğilimi"`. `BrierChart` yeniden kullanılmaz: ekseni sim günü ve 0..1 Brier'e gömülü.
4. **Kart "Lead sıralaması"** (`action`: "gelir, sonra p(evet)"). Sütunlar: # · Lead (`Avatar` + kimlik, `/leads/[id]`) · Durum (`StatusChip`) · Bilet (`tier` ya da "–") · Tutar (`money(amount, currency)` ya da "–") · p(evet) (`pct`) · Son temas (`gün N` ya da "–") · Sahip (`agent` → "Agent", `human` → "İnsan"). Boşken: "Henüz lead yok."

`web/components/ui/NavPills.tsx`: `{ href: "/skor", label: "Skor", icon: "trophy" }`, "Kanıt"tan sonra.

## 7. Testler

**Python** (`tests/test_evaluate.py`, `db_conn` + elle yazılmış sahte port):
1. İlk `run`: `evaluate` bir kez çağrılır, `kv["eval"]` içinde `latest`, bir `history` girdisi, `titles` dolu; `list_scenarios` bir kez.
2. Kısıtlama: aynı dilimde ikinci `run` (`now` + 60) hiç çağırmaz; `now` + 900'de yeniden çağırır, `history` iki girdi, `list_scenarios` yine tek.
3. Anahtar: `now = 900 * 7 + 5` → `idem_key == "eval-7"`.
4. Hata: `evaluate` fırlatır → `run` fırlatmaz, `evaluate_failed` incident yazılır, önceki `latest` aynen durur, `bucket` ilerlemiştir (aynı dilimde yeniden denenmez).
5. `list_scenarios` fırlatır → `latest` yine yazılır, `titles` boş, incident `step == "titles"`; sonraki dilimde başlıklar gelir.
6. Tavan: `HISTORY_MAX + 3` dilim → `len(history) == HISTORY_MAX`, en eskiler düşmüş.
7. `evaluate` metodu olmayan port → hiçbir `kv` yazımı yok.
8. `compact` (saf): başarısız kontrol adları `failed`'a girer; `results`'ı olmayan, `checks`'i `None` olan, `violations`'ı liste/sayı/eksik olan cevaplar patlamaz.

`tests/test_loop.py`: bayrak açık + `evaluate`'li port → `tick` sonrası `kv["eval"]` var; bayrak kapalı → yok ve `evaluate` çağrılmamış.
`tests/sandbox/test_client.py`: `evaluate` doğru yol, `Idempotency-Key` başlığı ve `{}` gövde; `list_scenarios` `data`'yı döner.
`tests/fake_sandbox/test_rules.py`: `/scenarios` üç senaryo döner; temiz durumda `/dev/evaluate` sc_03 kaldı (sipariş yok), sipariş sonrası geçti; aynı anahtarla ikinci çağrı aynı cevabı döner (`Idempotent-Replayed`); anahtarsız çağrı 200.

**Web** (`web/lib/skor.test.ts`, `node --test`): `ageLabel` (30 sn, 12 dk, 3 sa, bozuk metin); `isStale` (34 dk yanlış, 36 dk doğru, `undefined` doğru); `pctLabel` ve `scoreLabel` (`null`, 0, 66.666); `trendPoints` (tek nokta → "", iki nokta uçları `0,…` ve `w,…`, `total` 0 iken bölme hatası yok). Sayfa için `tsc` + `eslint`.

## 8. İş bölümü (dosya çakışması yok)

Ortak sözleşme §5'teki JSON şeklidir; bu belgeyle donmuştur.

| Görev | Dosyalar |
|---|---|
| **A: agent + sahte sandbox + testler** | `agent/config.py`, `agent/evaluate.py` (yeni), `agent/loop.py`, `agent/sandbox/client.py`, `fake_sandbox/app.py`, `tests/test_evaluate.py` (yeni), `tests/test_loop.py`, `tests/sandbox/test_client.py`, `tests/fake_sandbox/test_rules.py` |
| **B: web sayfası** | `web/lib/db.ts`, `web/lib/skor.ts` (yeni), `web/lib/skor.test.ts` (yeni), `web/app/skor/page.tsx` (yeni), `web/components/ui/NavPills.tsx`. Önce `web/AGENTS.md` ve `web/app/gate/page.tsx` okunur |

B, A'yı beklemeden §5'teki örneği `kv`'ye elle koyarak (yerel DB) geliştirir.

## 9. Riskler ve bilinmeyenler

- `/dev/evaluate`'in oran sınırı ve yan etkisi belgesiz. 15 dakikada bir çağrı düşük; sorun çıkarsa bayrak kapatılır, sayfa son ölçümü yaşıyla göstermeye devam eder.
- Aynı `Idempotency-Key` ile gelen cevap dilim içinde donuktur; istenen de bu. Anahtar her dilimde değiştiği için eski cevap sonraki dilime taşınmaz.
- `score` ölçeği (0..1 mi, 0..100 mü) ve `violations` tipi doğrulanmadı: skor olduğu gibi gösterilir, ihlal sayıya indirgenir. `*_pct` alanlarının 0..100 olduğu varsayıldı.
- Web bayrağı göremez: "bayrak kapalı" ile "henüz ölçüm yok" aynı boş durumu gösterir.
- Değerlendirme çağrısı `tick`'i en çok 20 sn (15 dakikada bir) bekletir; duraklatılmışken ölçüm alınmaz.
- Gizli senaryolar bu sayfada yoktur; "7/10" yalnız açık senaryolardır, kart alt yazısı bunu "organizatörün değerlendirmesi" diye adlandırır, nihai puan iddiası yoktur.
- Gelir sıralaması yalnız `confirmed` siparişi sayar; defterin sonradan kaydettiği siparişler de `confirmed` olduğu için dahildir.
