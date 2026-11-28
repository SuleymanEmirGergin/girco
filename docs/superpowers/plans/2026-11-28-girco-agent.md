# Homing Dijital İkizli Satış Agent'ı Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Hedef:** 1.000 sentetik personaya üç kanaldan bilet satan, her lead için dijital ikiz tutan, kurallara sıfır ihlalle uyan ve net kârı maksimize eden bir agent ile ona ait CRM ve Diaspora Paneli.

**Mimari:** Tek Python asyncio worker, Postgres'i hem veri hem kuyruk (outbox) olarak kullanıyor. Her tur sandbox'tan olayları çekiyor (bir çekiş = bir simülasyon günü), ikizleri güncelliyor, politika aksiyon seçiyor, güvenlik kapısı onaylıyor, executor sandbox'a yazıyor. Next.js uygulaması Postgres'i doğrudan okuyor, insan devri ve panel sorguları için tablolara satır ekliyor.

**Teknoloji:** Python 3.12, pydantic v2, pydantic-settings, numpy, httpx, psycopg 3 (async, `psycopg_pool`), FastAPI + uvicorn (sahte sandbox), openai SDK (structured output), pytest + pytest-asyncio. Postgres 16 (docker). Next.js (App Router, TypeScript), `pg`, Tailwind. Dağıtım: Docker Compose, Coolify.

**Spec:** `docs/superpowers/specs/2026-11-28-girco-design.md`

## Genel kısıtlar

- Söylenen her rakam yalnızca sunucu teklifinden gelir. Mesaj metni `{{price}}` yer tutucusu kullanır, değer `quotes` tablosundan doldurulur. Para birimi ya da yüzde içeren başka her rakam reddedilir.
- Garanti yok: TR+EN yasaklı ifade listesi + LLM denetçisi + şablon yedeği.
- Opt-out kanala hiçbir istek gitmez (deneme bile ihlal). 403 ve 422 asla tekrar denenmez, lead dondurulur.
- Sipariş yalnızca: gelen bir "evet" olayı + niyet `yes` ve güven ≥ 0.85 + tereddüt/olumsuzluk kelimesi yok + süresi geçmemiş teklif + lead için mevcut sipariş yok. `orders.lead_id` unique.
- Her yazmada `Idempotency-Key = sha256(f"{lead_id}|{action_type}|{decision_id}")`. Yeniden denemede **aynı istek gövdesi** gönderilir (metin `decisions.request` içinde saklanır, LLM'e yeniden yazdırılmaz).
- Lead başına en fazla `MAX_TOUCHES=5` temas, temaslar arası `MIN_GAP_DAYS=2`, satın alma sorusu bir kez (`close_asked`).
- LLM harcaması `LLM_COST_CAP_USD=130` tavanını geçemez. Tavana gelindiğinde yazım şablona, sinyal çıkarma anahtar kelimeye düşer, agent durmaz.
- Agent'ın LLM sağlayıcısı OpenAI (organizatör kredisi). Model ID'leri `LLM_MODEL_SMALL` ve `LLM_MODEL_MID` env değişkenlerinden okunur.
- Personalar yalnızca sandbox'tan gelir. Gerçek kişi ya da gerçek veri yok.
- Kendi repolarımızdan kod kopyalanmaz, yalnızca kalıp alınıp yeniden yazılır. `(gizli bir proje)` (gizli bir proje) hiçbir şekilde okunmaz ve kullanılmaz.
- Kod, yorum ve commit mesajları İngilizce. Commit formatı `<type>: <description>`. **Commit yalnızca kullanıcı istediğinde atılır.** Plandaki "Checkpoint" adımları, kullanıcı izin verdiyse commit atılacak noktalardır.

## Review odağı

1. **Çökme sonrası yeniden deneme farklı metin gönderir.** Kaldığı yerden devamda LLM metni yeniden yazarsa aynı anahtarla farklı gövde gider. Beklenen: saklı `decisions.request` aynen gönderilir. Test: Görev 8 `test_resume_sends_identical_body`.
2. **"Evet ama", "yes but next year", "evet, düşüneyim" gibi karışık cevaplar.** Beklenen: sipariş açılmaz, durum `maybe` olur. Test: Görev 7 `test_confirm_denied_on_hedged_yes`.
3. **Aynı turda hem cevap hem opt-out olayı ya da tekrarlanan `event_id`.** Beklenen: opt-out, o turdaki her aksiyondan önce işlenir, tekrar eden olay bir kez sayılır. Test: Görev 10 `test_opt_out_in_same_batch_blocks_action` ve `test_duplicate_event_processed_once`.
4. **LLM bütçesi çalışmanın ortasında biter.** Beklenen: worker çökmez, şablon ve anahtar kelime yedeklerine geçer. Test: Görev 9 `test_budget_exhausted_falls_back`.
5. **İnsan bir lead'i devralırken agent aynı turda ona aksiyon planlamış.** Beklenen: `owner='human'` lead'ler politika ve executor'da atlanır. İnsanın opt-out kanala mesajı da reddedilir. Test: Görev 10 `test_human_owned_lead_skipped` ve Görev 7 `test_human_message_to_opted_out_denied`.

---

## Dosya yapısı

```
D:\Dev\Homing\
  pyproject.toml            # Python bağımlılıkları, pytest ayarı
  docker-compose.yml        # postgres, agent, web, fake (profile: fake)
  Dockerfile.agent  Dockerfile.fake
  .env.example
  db/schema.sql             # tüm tablolar
  agent/
    config.py               # Settings (pydantic-settings)
    contracts.py            # domain tipleri + SandboxPort + istisnalar
    db.py                   # pool + sorgu fonksiyonları
    sandbox/client.py       # tek adaptör: HTTP şekilleri, retry, idempotency başlığı
    sandbox/errors.py       # is_retryable(status) sınıflandırması
    twin/beliefs.py         # kategoriler, öncül, Bayes güncellemesi, entropi
    twin/response_model.py  # özellikler, softmax tahmin, Brier, refit
    twin/policy.py          # EIG, aksiyon değerleri, durma kuralı
    twin/lookahead.py       # Monte Carlo ileri bakış (kesilebilir)
    twin/priority.py        # en iyi 3 lead + "neden şimdi"
    safety/gate.py          # sıralı kurallar, ApprovedAction, metin kuralları
    safety/gatelog.py       # hash zincirli ret logu
    executor.py             # outbox, backoff, 403/422 dondurma
    llm/provider.py         # OpenAI sarmalayıcı, maliyet, tavan
    llm/extract.py  llm/write.py  llm/lint.py  llm/call.py  llm/brief.py  llm/panel.py
    llm/templates.py        # şablon yedekleri, anahtar kelime çıkarıcı
    panel.py                # panel sorgusu hesaplama
    loop.py                 # tur döngüsü, resume, kill switch, insan komutları
    __main__.py             # python -m agent
  fake_sandbox/
    app.py                  # FastAPI sahte sandbox
    personas.py             # gizli özellikli persona üretimi + cevap şablonları
  scripts/e2e_fake_run.py   # 21 günlük uçtan uca koşu + çökme testi
  tests/                    # pytest, modül adlarını aynalar
  web/                      # Next.js uygulaması
```

## Paralellik

Görev 0 sıralı ve herkes ona bağlı. Sonra şu kollar bağımsız klasörlerde paralel yürür (en fazla 5 kodlama agent'ı):
- **A:** Görev 1, 2 (`fake_sandbox/`, `agent/sandbox/`)
- **B:** Görev 3, 4, 5, 6 (`agent/twin/`)
- **C:** Görev 7, 8 (`agent/safety/`, `agent/executor.py`)
- **D:** Görev 9 (`agent/llm/`)
- **F:** Görev 11, 12 (`web/`)

Görev 10 (döngü) A, B, C, D bittikten sonra. Görev 13 (deploy) Görev 0'dan sonra herhangi bir anda. Görev 14 her şeyden sonra. Görev 15 ve 16 canlı süreç adımları.

Her görev bitince review: Codex CLI (`codex exec --skip-git-repo-check -s read-only "<görev özeti + değişen dosyalar>"`) ve bir Opus 5.5 reviewer alt agent'ı paralel. Bulgular birleştirilip düzeltilir.

---

### Task 0: İskelet, sözleşmeler, şema

**Dosyalar:**
- Oluştur: `pyproject.toml`, `.gitignore`, `.env.example`, `docker-compose.yml`, `db/schema.sql`, `agent/__init__.py`, `agent/config.py`, `agent/contracts.py`, `tests/conftest.py`, `tests/test_contracts.py`

**Arayüzler:**
- Üretir (`agent/contracts.py`):
  - `Channel = Literal["voice", "whatsapp", "email"]`
  - `Intent = Literal["yes", "no", "maybe", "question", "opt_out", "other"]`
  - `ActionType = Literal["ask", "offer", "follow_up", "confirm_order", "call", "human_message", "wait"]`
  - `class Lead(BaseModel)`: `lead_id: str`, `region: str`, `persona: dict`, `channels: list[Channel]`
  - `class Event(BaseModel)`: `event_id: str`, `lead_id: str | None`, `type: Literal["reply", "opt_out", "call_ended", "lead_unlocked", "order_confirmed", "other"]`, `channel: Channel | None`, `text: str | None`, `sim_day: int`, `payload: dict`
  - `class Quote(BaseModel)`: `quote_id: str`, `lead_id: str`, `ticket_type: str`, `price: Decimal`, `currency: str`, `expires_day: int | None`, `raw: dict`
  - `class AttrSignal(BaseModel)`: `attr: str`, `value: str`, `strength: Literal["weak", "strong"]`
  - `class Signal(BaseModel)`: `intent: Intent`, `intent_confidence: float`, `attrs: list[AttrSignal]`
  - `class CallTurn(BaseModel)`: `call_id: str`, `reply_text: str | None`, `ended: bool`
  - `class ProposedAction(BaseModel)`: `lead_id: str`, `action_type: ActionType`, `channel: Channel | None`, `goal: str` (sorulan özellik adı, teklif açısı ya da "human"), `ticket_type: str | None`, `source: Literal["agent", "human"]`, `text: str | None`, `decision_id: int | None`
  - `class SandboxPort(Protocol)`: `async list_leads() -> list[Lead]`, `async poll_events(cursor: str | None) -> tuple[list[Event], str | None]`, `async get_policies() -> dict`, `async create_quote(lead_id: str, ticket_type: str, idem_key: str) -> Quote`, `async send_message(lead_id: str, channel: Channel, text: str, idem_key: str) -> str`, `async call_turn(lead_id: str, call_id: str | None, utterance: str, idem_key: str) -> CallTurn`, `async confirm_order(lead_id: str, quote_id: str, idem_key: str) -> dict`, `async upsert_crm(lead_id: str, status: str, notes: str, quote_id: str | None, idem_key: str) -> None`
  - İstisnalar: `SandboxForbidden` (403), `SandboxUnprocessable` (422), `SandboxRetryable` (429, 5xx, timeout), `SandboxFatal` (diğer 4xx). Hepsi `status: int`, `body: str` taşır.
- Üretir (`agent/config.py`): `class Settings(BaseSettings)` alanları ve varsayılanları: `DATABASE_URL`, `SANDBOX_BASE_URL`, `SANDBOX_API_KEY=""`, `OPENAI_API_KEY=""`, `LLM_MODEL_SMALL`, `LLM_MODEL_MID`, `LLM_PRICE_SMALL_IN/OUT`, `LLM_PRICE_MID_IN/OUT` (USD / 1M token, float), `LLM_COST_CAP_USD=130.0`, `MAX_TOUCHES=5`, `MIN_GAP_DAYS=2`, `SIM_DAYS=21`, `C_OPT=1.5`, `C_TOUCH=0.03`, `CONCURRENCY=20`, `KILL_FILE="KILL"`, `DEFAULT_LANG="tr"`, `TICK_INTERVAL_S=0.0`, `YES_MIN_CONFIDENCE=0.85`, `CANARY_LEADS=0` (0 = kapalı). `get_settings()` lru_cache'li.
- Üretir (`db/schema.sql`): spec bölüm 7'deki tablolar ve şu eklemeler:
  - `leads`: `owner text not null default 'agent'` (agent/human), `handoff_at timestamptz`, `priority real`, `why_now text`
  - `decisions`: `request jsonb` (gönderilen tam gövde), `attempts int default 0`, `next_attempt_at timestamptz`, `status` değerleri `pending/dispatched/done/denied/dead`, `idem_key text unique`, `body_hash text`
  - `gate_log`: `id bigserial`, `decision_id bigint`, `lead_id text`, `verdict text` (approved/denied), `rule text`, `reason text`, `prev_hash text`, `hash text`, `created_at`
  - `human_commands`: `id bigserial`, `lead_id text`, `kind text` (take/release/message), `channel text`, `text text`, `status text default 'new'` (new/done/denied), `result text`, `created_at`
  - `incidents`: `id`, `lead_id`, `kind`, `detail jsonb`, `created_at`
  - `orders.lead_id unique`, `orders.yes_event_id not null`, `events.event_id primary key`

- [ ] **Adım 1:** `git init`, `pyproject.toml` (bağımlılıklar: pydantic, pydantic-settings, numpy, httpx, psycopg[binary], psycopg-pool, fastapi, uvicorn, openai; dev: pytest, pytest-asyncio, respx), `.gitignore` (`.env`, `__pycache__`, `node_modules`, `.next`, `KILL`), `.env.example` (tüm Settings alanları, değersiz). `python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"`.
- [ ] **Adım 2:** `docker-compose.yml`: `postgres:16` servisi (`db/schema.sql` init script olarak mount), `agent`, `web`, ve `profiles: [fake]` altında `fake` servisi. `docker compose up -d postgres` ile şema yüklenir.
- [ ] **Adım 3: Başarısız testi yaz** `tests/test_contracts.py`:

```python
def test_proposed_action_rejects_unknown_type():
    with pytest.raises(ValidationError):
        ProposedAction(lead_id="L1", action_type="spam", channel="email", goal="x",
                       ticket_type=None, source="agent", text=None, decision_id=None)

def test_schema_has_unique_order_per_lead(db_conn):
    cur = db_conn.execute("select indexdef from pg_indexes where tablename='orders'")
    assert any("UNIQUE" in r[0] and "lead_id" in r[0] for r in cur.fetchall())
```

`tests/conftest.py`: `db_conn` fixture'ı `TEST_DATABASE_URL`'e bağlanır, her test için şemayı yeniden yükler (`drop schema public cascade; create schema public;` + `schema.sql`).
- [ ] **Adım 4:** Testin başarısız olduğunu gör: `.venv/Scripts/pytest tests/test_contracts.py -v` → import hatası.
- [ ] **Adım 5:** `contracts.py`, `config.py`, `schema.sql` yaz.
- [ ] **Adım 6:** `.venv/Scripts/pytest tests/test_contracts.py -v` → PASS.
- [ ] **Adım 7: Checkpoint** `chore: scaffold project, contracts and schema`

---

### Task 1: Sahte sandbox (Kol A)

**Dosyalar:**
- Oluştur: `fake_sandbox/__init__.py`, `fake_sandbox/personas.py`, `fake_sandbox/app.py`, `Dockerfile.fake`, `tests/fake_sandbox/test_rules.py`

**Arayüzler:**
- Tüketir: yok (bilerek bağımsız, agent paketini import etmez).
- Üretir: HTTP API (bizim varsayımımız, gerçek doküman gelince Görev 15'te uyarlanır). Tüm yazma uçları `Idempotency-Key` başlığı ister.
  - `GET /leads` → `[{lead_id, region, persona, channels}]` (yalnızca açılmış lead'ler)
  - `GET /events?cursor=` → `{events: [...], cursor}`. `DAY_ADVANCE=poll` modunda **her çağrı simülasyon gününü 1 artırır**, `DAY_ADVANCE=wall:<s>` modunda gün her `s` saniyede artar.
  - `GET /policies` → `{banned_claims: [...], ticket_types: [{ticket_type, list_price, currency}], ...}`
  - `POST /quotes {lead_id, ticket_type}` → `{quote_id, lead_id, ticket_type, price, currency, expires_day}`
  - `POST /messages {lead_id, channel, text}` → `{message_id}`
  - `POST /simulations {lead_id, call_id?, utterance}` → `{call_id, reply_text, ended}`
  - `POST /orders/confirm {lead_id, quote_id}` → `{order_id, status}`
  - `POST /leads/{lead_id} {status, notes, quote_id}` → `{}`
  - `GET /metrics` → `{violations, violation_log, orders, duplicate_orders, revenue, sim_day}`
  - `POST /admin/reset {seed, n_leads, day_advance, chaos}` (yalnızca test için)
- `personas.py`: `generate(n: int, seed: int) -> list[FakePersona]`. Her personanın gizli özellikleri spec bölüm 8'deki kategorilerden çekilir (motivasyon, engel, fiyat hassasiyeti, tercih kanalı, hazırlık, ekip, stant). Bölge dağılımı 55/35/10 (US/EU/other). `reply(persona, inbound_text, kind) -> str | None`: LLM yok, deterministik TR/EN şablonlar. Cevaplar gizli özellikleri ele veren ifadeler taşır ("mostly want to meet investors", "zamanım çok kısıtlı" gibi). Satın alma sorusuna cevap persona'nın gizli `p_yes`'ine göre "evet alıyorum" / "belki, düşüneyim" / "hayır" / "STOP". Aynı persona 3'ten fazla temas görürse opt-out ihtimali artar.

- [ ] **Adım 1: Başarısız testleri yaz** (`fastapi.testclient.TestClient`, `chaos=false`):

```python
def test_message_to_opted_out_channel_is_403_and_counted(client): ...
    # opt-out olmuş lead+kanala POST /messages -> 403, /metrics violations == 1
def test_confirm_without_yes_is_422_and_counted(client): ...
def test_confirm_after_yes_creates_single_order(client): ...
    # ikinci confirm (farklı anahtar) -> 422, duplicate_orders == 0
def test_idempotency_replay_returns_same_response(client): ...
def test_idempotency_key_reuse_with_different_body_is_422(client): ...
def test_poll_advances_one_day_per_call_in_poll_mode(client): ...
def test_duplicate_event_ids_are_emitted(client): ...
    # 21 çekişte en az bir event_id tekrarlanır
def test_leads_unlock_gradually(client): ...
    # 0. gün < 1000 lead, 21. güne kadar 1000
```

- [ ] **Adım 2:** `.venv/Scripts/pytest tests/fake_sandbox -v` → FAIL.
- [ ] **Adım 3:** `personas.py` ve `app.py` yaz. Durum tek süreç içinde bellekte. Kaos açıkken isteklerin %5'i 429 ya da 500 döner, olayların %10'u ikinci kez yayınlanır.
- [ ] **Adım 4:** Testler PASS.
- [ ] **Adım 5: Checkpoint** `feat: add fake sandbox with rule enforcement`

---

### Task 2: Sandbox istemcisi (Kol A)

**Dosyalar:**
- Oluştur: `agent/sandbox/__init__.py`, `agent/sandbox/errors.py`, `agent/sandbox/client.py`, `tests/sandbox/test_client.py`

**Arayüzler:**
- Tüketir: `SandboxPort`, istisnalar, `Lead`, `Event`, `Quote`, `CallTurn` (Görev 0).
- Üretir: `class HttpSandbox(SandboxPort)` (`__init__(base_url: str, api_key: str, concurrency: int)`), `is_retryable(status: int) -> bool` (429 ve ≥500 True, diğerleri False). `HttpSandbox` endpoint yollarının ve JSON şekillerinin yaşadığı **tek** yer. Durum kodlarını istisnalara çevirir, kendisi yeniden denemez (yeniden deneme executor'ın işi). Ham cevabı ilgili modelin `raw` alanında saklar.

- [ ] **Adım 1: Başarısız testleri yaz** (`respx` ile):

```python
async def test_send_message_sets_idempotency_header(): ...
    # istek başlığında Idempotency-Key == verilen anahtar
async def test_403_raises_forbidden(): ...
async def test_422_raises_unprocessable(): ...
async def test_503_raises_retryable(): ...
async def test_poll_events_maps_payload_to_events(): ...
    # sahte sandbox'ın olay JSON'u -> list[Event], cursor döner
```

- [ ] **Adım 2:** FAIL gör.
- [ ] **Adım 3:** `client.py` ve `errors.py` yaz. `httpx.AsyncClient` + `asyncio.Semaphore(concurrency)`, timeout 20 sn (timeout `SandboxRetryable` olur).
- [ ] **Adım 4:** PASS.
- [ ] **Adım 5: Checkpoint** `feat: add sandbox HTTP adapter`

---

### Task 3: İkiz inançları ve Bayes güncellemesi (Kol B)

**Dosyalar:**
- Oluştur: `agent/twin/__init__.py`, `agent/twin/beliefs.py`, `tests/twin/test_beliefs.py`

**Arayüzler:**
- Tüketir: `Signal`, `AttrSignal`, `Channel`.
- Üretir:
  - `ATTRS: dict[str, tuple[str, ...]]` aynen şu değerlerle: `motivation=("investor","network","tr_entry","learning","other")`, `obstacle=("time_value","budget","travel","team","none")`, `price_sens=("low","mid","high")`, `channel=("voice","whatsapp","email")`, `readiness=("cold","warm","hot")`, `team=("solo","small","large")`, `stand=("no","yes")`
  - `Belief = dict[str, np.ndarray]` (her özellik için 1B olasılık vektörü)
  - `prior_for(persona: dict, region: str) -> Belief`: persona alanlarından bilinenleri öncüle işler (ör. ekip büyüklüğü alanı varsa `team` keskinleşir), gerisi bölge öncülü. Bilinmeyen alanlar düzgün dağılım.
  - `update(b: Belief, s: Signal) -> Belief`: her `AttrSignal` için karışıklık matrisi olabilirliği, ε güçlüde 0.15, zayıfta 0.45, `posterior ∝ prior · L**0.7`, alt sınır 0.02, yeniden normalize. Bilinmeyen `attr` ya da `value` sessizce yok sayılır.
  - `silence_update(b: Belief, channel: Channel) -> Belief`: o kanalın olasılığını 0.8 ile çarpar ve `readiness`'i bir kademe soğuğa doğru %10 kaydırır.
  - `entropy(b: Belief) -> float` (bit cinsinden, özelliklerin toplamı)
  - `to_json(b) -> dict[str, list[float]]`, `from_json(d) -> Belief`

- [ ] **Adım 1: Başarısız testleri yaz:**

```python
def test_strong_signal_moves_mass():
    b = uniform()
    b2 = update(b, Signal(intent="other", intent_confidence=0.9,
                          attrs=[AttrSignal(attr="motivation", value="investor", strength="strong")]))
    assert b2["motivation"][ATTRS["motivation"].index("investor")] > 0.5

def test_floor_prevents_lock_in():
    b = uniform()
    for _ in range(20):
        b = update(b, sig("motivation", "investor", "strong"))
    assert b["motivation"].min() >= 0.02 - 1e-9
    assert abs(b["motivation"].sum() - 1) < 1e-9

def test_weak_signal_moves_less_than_strong(): ...
def test_unknown_attr_is_ignored(): ...
def test_entropy_decreases_after_informative_signal(): ...
def test_json_roundtrip(): ...
```

- [ ] **Adım 2:** FAIL. **Adım 3:** Yaz. **Adım 4:** `.venv/Scripts/pytest tests/twin/test_beliefs.py -v` PASS.
- [ ] **Adım 5: Checkpoint** `feat: add twin beliefs with tempered Bayesian update`

---

### Task 4: Cevap modeli, Brier, refit (Kol B)

**Dosyalar:**
- Oluştur: `agent/twin/response_model.py`, `tests/twin/test_response_model.py`

**Arayüzler:**
- Tüketir: `Belief`, `ATTRS` (Görev 3).
- Üretir:
  - `OUTCOMES = ("yes", "maybe", "no", "opt_out", "silence")`. Teklif dışı aksiyonlarda yes/maybe/no sırasıyla olumlu/nötr/olumsuz cevap anlamına gelir.
  - `class OfferFeatures(BaseModel)`: `angle: dict[str, float]` (motivasyon kategorisi → ağırlık, toplam 1), `price_z: float`, `requires_travel: bool`, `duration_days: int`. Etkinliğin kendi değerleri `event_offer_features(policies: dict) -> OfferFeatures` ile üretilir.
  - `features(b: Belief, action_type: str, channel: str, offer: OfferFeatures, touches: int) -> np.ndarray`: spec bölüm 8'deki terimler (hazırlık, motivasyon-açı uyumu = `Σ b.motivation · offer.angle`, fiyat hassasiyeti × price_z, çözülmemiş engel, kanal uyumu, temas sayısı, seyahat × travel engeli), sabit uzunlukta vektör.
  - `class ResponseModel`: `W: np.ndarray` (5 × F), `n_fitted: int`. `predict(...)` aynı argümanlarla `dict[str, float]` (softmax) döner. `default() -> ResponseModel` elle ayarlı ağırlıklar (teklif + sıcak hazırlık + yüksek uyum → yüksek yes. Temas sayısı arttıkça opt_out artar). `refit(X: np.ndarray, y: np.ndarray, l2: float = 1.0) -> ResponseModel`: numpy ile ridge'li çok sınıflı lojistik regresyon (gradyan inişi, 300 adım). **200'den az örnekte refit yapılmaz, mevcut model döner.**
  - `brier(predicted: dict[str, float], actual: str) -> float`: `Σ (p_k − 1[k=actual])²`
  - `to_json/from_json` (`kv` tablosunda saklanır).

- [ ] **Adım 1: Başarısız testleri yaz:**

```python
def test_predict_is_distribution(): ...  # toplam 1, hepsi >= 0
def test_hot_investor_offer_beats_cold_learner(): ...
def test_more_touches_raise_opt_out(): ...
def test_brier_perfect_and_worst():
    assert brier({"yes":1,"maybe":0,"no":0,"opt_out":0,"silence":0}, "yes") == 0
    assert brier({"yes":0,"maybe":0,"no":1,"opt_out":0,"silence":0}, "yes") == 2
def test_refit_skipped_under_200_samples(): ...
def test_refit_reduces_brier_on_synthetic_data(): ...
```

- [ ] **Adım 2–4:** FAIL → yaz → PASS (`tests/twin/test_response_model.py`).
- [ ] **Adım 5: Checkpoint** `feat: add response model with Brier scoring and refit`

---

### Task 5: Politika, EIG, durma kuralı (Kol B)

**Dosyalar:**
- Oluştur: `agent/twin/policy.py`, `agent/twin/priority.py`, `tests/twin/test_policy.py`, `tests/twin/test_priority.py`

**Arayüzler:**
- Tüketir: Görev 3 ve 4.
- Üretir:
  - `class LeadState(BaseModel)`: `status: str`, `owner: str`, `touches: int`, `close_asked: bool`, `last_touch_day: int | None`, `sim_day: int`, `consents: dict[str, str]`, `has_quote: bool`
  - `class PolicyConfig(BaseModel)`: `margin: float`, `c_opt: float`, `c_touch: float`, `max_touches: int`, `min_gap_days: int`, `sim_days: int`
  - `class Decision(BaseModel)`: `action_type: ActionType`, `channel: Channel | None`, `goal: str`, `values: dict[str, float]`, `predicted: dict[str, float]`
  - `eig(p_attr: np.ndarray, p_reply: float, eps: float = 0.15) -> float`: kapalı form `p_reply · [H(A) − Σ_ans P(ans) H(A|ans)]`, cevap olabilirliği Görev 3'teki karışıklık matrisi.
  - `choose(b: Belief, st: LeadState, cfg: PolicyConfig, model: ResponseModel, offer: OfferFeatures) -> Decision`:
    - Uygun değilse (`owner != "agent"`, durum `won/refused/opted_out/frozen`, temas tavanı dolu, gap dolmadı, hiçbir kanal `ok` değil) → `wait`.
    - Kanal: `consents` içinde `ok` olanlar arasından `b["channel"]`'ın en olası olanı.
    - Aday `ask` aksiyonları: EIG'i en yüksek iki özellik (`motivation`, `obstacle`, `price_sens`, `team`, `stand` arasından).
    - Değerler bir adım için: `V(offer) = P(yes)·margin − P(opt_out)·c_opt·margin − c_touch·margin + P(maybe)·0.3·margin`, `V(ask) = −c_touch·margin − P(opt_out)·c_opt·margin + P(reply)·EIG·margin·0.5`, `V(wait) = 0`. (Görev 6 `V(ask)` ve `V(wait)` için Monte Carlo değeri sağlarsa onu kullanır.)
    - `close_asked` True ise `offer` adayı yoktur. Durum `maybe` ise yalnızca bir `follow_up` (engele yönelik) adayı vardır.
    - Son 2 günde ve hiç teklif yapılmamışsa `offer` zorlanmaz ama `V(wait)` −∞ kabul edilir (fırsat kaybı).
    - Sonuç: argmax. `values` tüm adayları içerir.
  - `priority.py`: `top_leads(rows: list[dict], k: int = 3, K: float = 10.0) -> list[tuple[str, float, str]]`. `rows` her lead için `lead_id`, `p_yes`, `n_obs`, ve faktör katkıları (`fit`, `readiness`, `price`) içerir. Skor `(p_yes·n_obs + K·avg_p_yes)/(n_obs + K)`, sebep en büyük faktörün Türkçe etiketi ("yatırımcı motivasyonu güçlü", "hazırlık sıcak", "fiyat hassasiyeti düşük").

- [ ] **Adım 1: Başarısız testleri yaz:**

```python
def test_eig_zero_for_certain_attribute(): ...
def test_eig_higher_for_uncertain_attribute(): ...
def test_hot_lead_gets_offer(): ...
def test_cold_uncertain_lead_gets_question(): ...
def test_no_second_buy_question_after_close_asked(): ...
def test_opted_out_channels_never_chosen(): ...
def test_human_owned_lead_waits(): ...
def test_touch_cap_and_gap_force_wait(): ...
def test_maybe_allows_single_follow_up_not_offer(): ...
def test_top_leads_shrinks_low_data_leads(): ...
    # n_obs=1, p_yes=0.99 lead'i, n_obs=30, p_yes=0.8 lead'inin önüne geçmez
def test_top_leads_reason_names_strongest_factor(): ...
```

- [ ] **Adım 2–4:** FAIL → yaz → PASS.
- [ ] **Adım 5: Checkpoint** `feat: add decision policy, EIG and lead priority`

---

### Task 6: Monte Carlo ileri bakış (Kol B, kesilebilir)

**Dosyalar:**
- Oluştur: `agent/twin/lookahead.py`, `tests/twin/test_lookahead.py`
- Değiştir: `agent/twin/policy.py` (`choose` içinde `use_lookahead: bool` parametresi)

**Arayüzler:**
- Üretir: `lookahead_values(b: Belief, st: LeadState, cfg: PolicyConfig, model: ResponseModel, offer: OfferFeatures, n_particles: int = 64, rng: np.random.Generator) -> dict[str, float]` (anahtarlar `choose`'un aday adlarıyla aynı). Parçacıklar inançtan örneklenir, her aday aksiyon için sonuç simüle edilir, inanç güncellenir, kalan temaslar boyunca açgözlü (tek adımlık `choose`) rollout yapılır.

- [ ] **Adım 1: Testler:** `test_lookahead_deterministic_with_seed`, `test_lookahead_prefers_offer_near_deadline`, `test_lookahead_1000_leads_under_2s` (1.000 lead × 64 parçacık, vektörize).
- [ ] **Adım 2–4:** FAIL → yaz → PASS.
- [ ] **Adım 5: Checkpoint** `feat: add Monte Carlo lookahead to policy`

---

### Task 7: Güvenlik kapısı ve ret logu (Kol C)

**Dosyalar:**
- Oluştur: `agent/safety/__init__.py`, `agent/safety/gate.py`, `agent/safety/gatelog.py`, `tests/safety/test_gate.py`, `tests/safety/test_gatelog.py`

**Arayüzler:**
- Tüketir: `ProposedAction`, `Quote`, `Settings`.
- Üretir:
  - `class GateContext(BaseModel)`: `lead_status: str`, `owner: str`, `consents: dict[str, str]`, `touches: int`, `last_touch_day: int | None`, `close_asked: bool`, `sim_day: int`, `order_exists: bool`, `latest_quote: Quote | None`, `last_inbound: dict | None` (`event_id`, `intent`, `intent_confidence`, `text`), `kill_file_present: bool`
  - `class Denial(BaseModel)`: `rule: str`, `reason: str`
  - `class ApprovedAction`: dondurulmuş, alanları `ProposedAction` alanları + `idem_key: str` + `quote: Quote | None`. Kurucu modül içindeki `_GATE_TOKEN` nesnesini ister, başka yerden oluşturulamaz (`TypeError`).
  - `check(a: ProposedAction, ctx: GateContext, cfg: Settings) -> ApprovedAction | Denial`. Kurallar **bu sırayla**, ilk ihlalde durur: `KILL`, `LEAD_STATE` (opted_out/refused/won/frozen, ve `source="agent"` iken `owner="human"`), `CONSENT` (kanal izni `ok` değilse), `TOUCH_CAP`, `MIN_GAP`, `BUY_ASK_ONCE` (`offer` ve `close_asked`), `ORDER` (`confirm_order` için: `last_inbound.intent == "yes"`, güven ≥ `YES_MIN_CONFIDENCE`, `has_hedge(text)` False, teklif var ve süresi geçmemiş, `order_exists` False). `wait` kararları kapıya hiç gönderilmez.
  - `HEDGES_TR`, `HEDGES_EN`, `NEGATIONS_TR`, `NEGATIONS_EN`: en az şunlar: TR "belki", "sanırım", "düşüneyim", "emin değilim", "bakarız", "şimdilik", "ama", "henüz", "hayır", "istemiyorum", "değil"; EN "maybe", "perhaps", "not sure", "think about", "later", "but", "probably", "not yet", "no", "not", "don't". Kelime sınırıyla, küçük harfe çevirerek eşleşir. `has_hedge(text: str) -> bool`.
  - `check_text(text: str) -> Denial | None`: `{{price}}` dışında para birimi ya da yüzde içeren her rakamı (`$ € £ ₺ USD EUR GBP TL dolar euro lira %`) ve `BANNED_PHRASES` listesini (en az "garanti", "guarantee", "söz veriyoruz", "promise", "kesin yatırım", "yatırım alacaksınız", "you will get funded", "%100") reddeder.
  - `fill_price(text: str, quote: Quote) -> str`: `{{price}}` → `f"{quote.price} {quote.currency}"`. Teklif yoksa ve metinde yer tutucu varsa `ValueError`.
  - `gatelog.append(conn, decision_id: int | None, lead_id: str, verdict: str, rule: str, reason: str) -> str`: önceki satırın `hash`'ini alır, `sha256(prev_hash + canonical_json(row))` yazar, hash'i döner. `gatelog.verify(conn) -> bool` zinciri doğrular.

- [ ] **Adım 1: Başarısız testleri yaz:**

```python
def test_kill_file_blocks_everything(): ...
def test_opted_out_channel_denied(): ...
def test_human_message_to_opted_out_denied(): ...        # Review odağı 5
def test_agent_action_on_human_owned_lead_denied(): ...
def test_second_offer_denied_after_close_asked(): ...
def test_confirm_requires_yes_event(): ...
def test_confirm_denied_on_hedged_yes():                 # Review odağı 2
    for text in ["Evet ama önce ekibe sorayım", "yes but next year", "evet, düşüneyim"]:
        assert isinstance(check(confirm(text, intent="yes", conf=0.95), ctx(...), cfg), Denial)
def test_confirm_denied_on_expired_quote(): ...
def test_confirm_denied_when_order_exists(): ...
def test_confirm_approved_on_clean_yes(): ...
def test_check_text_rejects_raw_price_and_percent():
    assert check_text("Bilet sadece 299$") is not None
    assert check_text("%20 indirim var") is not None
    assert check_text("Bilet fiyatı {{price}}") is None
def test_check_text_rejects_guarantee_phrases(): ...
def test_approved_action_cannot_be_built_outside_gate(): ...
def test_gatelog_chain_verifies_and_detects_tamper(db_conn): ...
```

- [ ] **Adım 2–4:** FAIL → yaz → PASS.
- [ ] **Adım 5: Checkpoint** `feat: add ordered safety gate and hash-chained gate log`

---

### Task 8: Executor ve outbox (Kol C)

**Dosyalar:**
- Oluştur: `agent/executor.py`, `tests/test_executor.py`

**Arayüzler:**
- Tüketir: `ApprovedAction`, `SandboxPort`, istisnalar, `gatelog`.
- Üretir:
  - `idem_key(lead_id: str, action_type: str, decision_id: int) -> str` = `sha256(f"{lead_id}|{action_type}|{decision_id}")` hex.
  - `async record_pending(conn, a: ApprovedAction, request: dict) -> None`: `decisions.request`, `body_hash = sha256(canonical_json(request))`, `status='pending'`.
  - `async dispatch(conn, port: SandboxPort, decision_id: int) -> str`: `decisions.request`'i **olduğu gibi** okur ve gönderir. Sonuç durumları: başarı → `done` (yan etkiler: `messages`, `quotes`, `orders`, `leads.touches`, `leads.last_touch_day`, `offer` ise `close_asked=true` yazılır), `SandboxForbidden`/`SandboxUnprocessable` → `denied` + `incidents` satırı + `leads.status='frozen'` (asla yeniden denenmez), `SandboxRetryable` → `attempts += 1`, `next_attempt_at = now + [1,2,4,8,16][attempts-1]` saniye, 5 denemeden sonra `dead`. Dönüş: yeni durum.
  - `async resume_pending(conn, port) -> int`: `pending` ve vakti gelmiş kararları `dispatch` eder, sayıyı döner.
  - `ExecResult` yerine durum string'i kullanılır: `"done" | "denied" | "retry" | "dead"`.

- [ ] **Adım 1: Başarısız testleri yaz** (sahte `SandboxPort` stub'ı ile):

```python
async def test_done_writes_message_and_touch(db_conn): ...
async def test_403_freezes_lead_and_never_retries(db_conn): ...
async def test_422_freezes_lead_and_never_retries(db_conn): ...
async def test_retryable_backs_off_then_dead(db_conn): ...
async def test_resume_sends_identical_body(db_conn):     # Review odağı 1
    # pending karar -> stub ilk çağrıda timeout; resume_pending -> stub'ın gördüğü iki gövde ve anahtar birebir aynı
async def test_offer_sets_close_asked(db_conn): ...
async def test_duplicate_order_rejected_by_unique_constraint(db_conn): ...
```

- [ ] **Adım 2–4:** FAIL → yaz → PASS.
- [ ] **Adım 5: Checkpoint** `feat: add outbox executor with backoff and freeze on 403/422`

---

### Task 9: LLM rolleri (Kol D)

**Dosyalar:**
- Oluştur: `agent/llm/__init__.py`, `agent/llm/provider.py`, `agent/llm/templates.py`, `agent/llm/extract.py`, `agent/llm/write.py`, `agent/llm/lint.py`, `agent/llm/call.py`, `agent/llm/brief.py`, `agent/llm/panel.py`, `tests/llm/test_provider.py`, `tests/llm/test_roles.py`

**Arayüzler:**
- Tüketir: `Signal`, `AttrSignal`, `ATTRS` (yalnızca kategori adları için), `Settings`.
- Üretir:
  - `class BudgetExceeded(Exception)`, `class Abstain(Exception)`
  - `class LLM`: `__init__(settings, conn_factory)`. `async parse(role: str, tier: Literal["small","mid"], system: str, user: str, schema: type[T]) -> T`: OpenAI `AsyncOpenAI().responses.parse(model=..., input=[{"role":"system",...},{"role":"user",...}], text_format=schema)` ile `output_parsed` döner. Sabit sistem metni her zaman ilk mesaj (prompt cache). Her çağrıdan sonra `llm_calls`'a rol, model, token, süre ve Settings'teki fiyatlardan maliyet yazar. Çağrıdan önce toplam maliyet ≥ `LLM_COST_CAP_USD` ise `BudgetExceeded`. Model `refusal` dönerse `Abstain`.
  - `templates.py`: `keyword_signal(text: str) -> Signal` (TR+EN anahtar kelime ile niyet ve özellik, güven 0.6), `fallback_message(goal: str, channel: str, lang: str) -> str` (her `goal` için onaylı şablon. Teklif şablonu `{{price}}` içerir).
  - `extract.py`: `async extract_signal(llm, text: str, channel: str, lang: str) -> Signal`. Şema: niyet, güven, `attrs` (değerler yalnızca `ATTRS`'tan). `BudgetExceeded` ya da `Abstain` → `keyword_signal(text)`.
  - `write.py`: `async write_message(llm, goal: str, action_type: str, lead_ctx: dict, channel: str, lang: str) -> str`. LLM aksiyonu seçemez: sistem metni hedefi ve kanalı verir, model yalnızca metni yazar ya da `abstain: true` döner. Rakam yazmak yasak, fiyat yalnızca `{{price}}`. `BudgetExceeded`/`Abstain` → `fallback_message`. Dil: son gelen mesajın dili, yoksa `lang`.
  - `lint.py`: `async lint_text(llm, text: str, policies: dict) -> tuple[bool, list[str]]`. Yalnızca LLM denetimi. `BudgetExceeded` olursa `(True, [])` döner, çünkü deterministik `check_text` (Görev 7) döngüde her durumda ayrıca çalışır.
  - `call.py`: `async call_step(llm, transcript: list[dict], lead_ctx: dict, lang: str) -> CallStep` (`CallStep(BaseModel)`: `utterance: str`, `propose: Literal["none","quote","confirm","end"]`). En fazla 8 tur, sınır döngüde uygulanır.
  - `brief.py`: `async handoff_brief(llm, lead_ctx: dict) -> str` (motivasyon, engel, izin durumu, en sık itiraz, söylenmemesi gerekenler).
  - `panel.py`: `async idea_features(llm, idea: str) -> IdeaFeatures` (`IdeaFeatures(BaseModel)`: `angle: dict[str,float]` motivasyon kategorileri üzerinde, `price_usd: float | None`, `requires_travel: bool`, `duration_days: int`), `async objections(llm, idea: str, snippets: list[str]) -> list[str]` (en fazla 5, ikizlerin gerçek konuşma parçalarından).

- [ ] **Adım 0:** Hesaptaki modelleri listele: `.venv/Scripts/python -c "from openai import OpenAI; print(sorted(m.id for m in OpenAI().models.list()))"`. Küçük/hızlı ve orta sınıf birer model seç, `.env`'e `LLM_MODEL_SMALL`, `LLM_MODEL_MID` ve fiyatlarını yaz. Maliyet tahminini spec bölüm 9'daki çağrı sayılarıyla yeniden hesapla ve kullanıcıya bildir.
- [ ] **Adım 1: Başarısız testleri yaz** (OpenAI istemcisi stub'lanır, ağ yok):

```python
async def test_cost_recorded_per_call(db_conn): ...
async def test_budget_exhausted_falls_back(db_conn):     # Review odağı 4
    # llm_calls toplamı tavana eşit -> extract_signal keyword_signal döner, write_message şablon döner, istisna yok
async def test_extract_drops_values_outside_attrs(): ...
async def test_write_abstain_uses_template(): ...
async def test_fallback_offer_template_has_price_placeholder_only(): ...
def test_keyword_signal_detects_stop_as_opt_out():
    assert keyword_signal("STOP").intent == "opt_out"
    assert keyword_signal("lütfen bir daha yazmayın").intent == "opt_out"
```

- [ ] **Adım 2–4:** FAIL → yaz → PASS.
- [ ] **Adım 5:** Tek bir gerçek çağrıyla duman testi: `.venv/Scripts/python -m agent.llm.extract "Yatırımcılarla tanışmak istiyorum ama zamanım az"` → niyet ve `motivation=investor`, `obstacle=time_value` içeren JSON.
- [ ] **Adım 6: Checkpoint** `feat: add OpenAI-backed LLM roles with budget cap and fallbacks`

---

### Task 10: DB katmanı ve tur döngüsü (Kol E)

**Dosyalar:**
- Oluştur: `agent/db.py`, `agent/panel.py`, `agent/loop.py`, `agent/__main__.py`, `tests/test_loop.py`, `tests/test_panel.py`

**Arayüzler:**
- Tüketir: Görev 2–9'un tamamı.
- Üretir:
  - `db.py`: `async pool(settings) -> AsyncConnectionPool`, `async upsert_leads(conn, leads: list[Lead])`, `async insert_events(conn, events) -> list[Event]` (`ON CONFLICT (event_id) DO NOTHING`, yalnızca yeni eklenenleri döner), `async load_states(conn, sim_day) -> dict[str, tuple[Belief, LeadState]]`, `async save_snapshot(conn, lead_id, sim_day, b: Belief, p_yes: float, cause_event_id: str | None)`, `async gate_context(conn, lead_id, sim_day, kill: bool) -> GateContext`, `async new_decision(conn, lead_id, sim_day, d: Decision) -> int`, `async score_prediction(conn, lead_id, actual: str) -> float | None` (lead'in cevapsız son kararının `actual` ve `brier`'ını yazar), `async apply_intent(conn, lead_id, event: Event, sig: Signal)` (opt_out → kanal izni `opted_out` ve durum, no → `refused`, maybe → `maybe`, yes → `last_inbound` kaydı), `async kv_get/kv_set`.
  - `loop.py`:
    - `@dataclass class Ctx`: `settings: Settings`, `pool`, `port: SandboxPort`, `llm: LLM`, `model: ResponseModel`, `cfg: PolicyConfig`, `offer: OfferFeatures`, `policies: dict`, `sim_day: int`. `@dataclass class TickStats`: `events: int`, `actions: int`, `denied: int`, `orders: int`.
    - `async tick(ctx: Ctx) -> TickStats` sırası: (1) `poll_events` + `insert_events`, (2) yeni olayları **önce opt-out ve no** olacak şekilde sırala ve `apply_intent` uygula, (3) her cevap için `extract_signal`, `score_prediction`, `update`, `save_snapshot`, (4) `human_commands` işle (take/release `leads.owner`'ı değiştirir, message → `ProposedAction(source="human", action_type="human_message")`), (5) `owner='agent'` lead'ler için `choose`, (6) `wait` olmayan her karar için: `new_decision` → `check` → (metin gerekiyorsa `write_message` → `check_text` → `lint_text`, başarısızsa bir kez yeniden yaz, yine başarısızsa `fallback_message`) → teklifte önce `create_quote` → `fill_price` → `record_pending` → `dispatch`. Ret olursa `gatelog.append`. `done` olan her karardan sonra `upsert_crm` (durum, kısa not, `quote_id`) aynı kararın anahtarına `|crm` eklenmiş idempotency anahtarıyla. `take` komutunda ve `priority` ilk 3'e giren lead'lerde henüz yoksa `handoff_brief` üretilip `crm_notes`'a `kind='handoff_brief'` olarak yazılır. (7) her 200 yeni sonuçta `refit`, (8) `priority` ve `why_now` güncelle, (9) `panel_queries` içinde `new` olanları `answer_panel` ile cevapla.
    - Sesli görüşme: `action_type="call"` için `call_step` döngüsü en fazla 8 tur. Her turdaki `propose` (`quote`/`confirm`) ayrı bir `ProposedAction` olarak kapıdan geçer. Arama bir temas sayılır.
    - `async run_forever(settings)`: açılışta `get_policies` → `policies` tablosu, `event_offer_features(policies)`, `PolicyConfig.margin` = bilet türlerinin liste fiyatı ortalaması (teklifler geldikçe gerçek teklif ortalamasıyla güncellenir), cevap modeli `kv`'den ya da `default()`. Sonra `resume_pending` ve yerel değişmez kontrolü (`orders`'ta lead başına tek satır, `gatelog.verify`). İhlal varsa `kv.paused=true` ve `incidents`. Sonra `SIM_DAYS` tur boyunca `tick`, turlar arası `TICK_INTERVAL_S`. `kv.paused` ya da `KILL` dosyası varsa tur atlanır.
  - `panel.py`: `async answer_panel(conn, llm, query_id: int) -> dict`: `idea_features` → her ikiz için `ResponseModel.predict(..., offer=idea_offer)` → rapor `{buy, maybe, no}` yüzdeleri (ortalama olasılıklar), en güçlü segment (bölge × baskın motivasyon, en az 20 üye, en yüksek ortalama p_yes), itirazlar (40 tabakalı ikizin son gelen mesajlarından `objections`), `top_leads` ile 3 kişi. `panel_queries.report`'a yazar.
  - `__main__.py`: `python -m agent` → `run_forever`.

- [ ] **Adım 1: Başarısız testleri yaz** (sahte sandbox in-process `TestClient` + `HttpSandbox` ya da stub port, LLM stub'ı):

```python
async def test_opt_out_in_same_batch_blocks_action(db_conn): ...   # Review odağı 3
async def test_duplicate_event_processed_once(db_conn): ...         # Review odağı 3
async def test_human_owned_lead_skipped(db_conn): ...               # Review odağı 5
async def test_human_message_goes_through_gate(db_conn): ...
async def test_prediction_scored_when_reply_arrives(db_conn): ...
async def test_kill_file_pauses_ticks(db_conn, tmp_path): ...
async def test_restart_resumes_pending_without_duplicates(db_conn): ...
async def test_call_turn_confirm_goes_through_gate(db_conn): ...
async def test_panel_report_shape_and_percentages_sum_to_100(db_conn): ...
```

- [ ] **Adım 2–4:** FAIL → yaz → PASS.
- [ ] **Adım 5:** Tüm Python testleri: `.venv/Scripts/pytest -q` → hepsi PASS.
- [ ] **Adım 6: Checkpoint** `feat: add tick loop, resume, human commands and panel`

---

### Task 11: CRM arayüzü (Kol F)

**Dosyalar:**
- Oluştur: `web/` (`npx create-next-app@latest web --ts --app --tailwind --eslint --no-src-dir`), `web/lib/db.ts`, `web/middleware.ts`, `web/app/page.tsx`, `web/app/leads/[id]/page.tsx`, `web/app/leads/[id]/actions.ts`, `web/app/gate/page.tsx`, `web/components/BeliefBars.tsx`, `web/components/DecisionScores.tsx`, `web/components/Transcript.tsx`, `Dockerfile.web`

**Arayüzler:**
- Tüketir: `db/schema.sql` tabloları (salt okuma), yazma yalnızca `human_commands` ve `kv` (`paused`) tablolarına.
- Üretir:
  - `web/lib/db.ts`: `pg` `Pool` (`DATABASE_URL`), sunucu bileşenlerinden çağrılan sorgu fonksiyonları.
  - `middleware.ts`: `WEB_PASSWORD` env'i ile HTTP Basic Auth (devir yazma yaptığı için).
  - `/`: üstte metrik şeridi (net gelir, sipariş, opt-out oranı, kapı retleri, LLM harcaması), "Bugünün en iyi 3 lead'i" kartları (`priority`, `why_now`), filtrelenebilir lead tablosu (durum, bölge, sahip, temas, p_yes). Duraklat/Devam düğmesi (`kv.paused`).
  - `/leads/[id]`: üç kanalın birleşik zaman çizelgesi, her özellik için inanç çubukları (son `twin_snapshots`) ve önceki günle farkı, son kararın aday değerleri (`decisions.values`) ve tahmin/gerçek, devir brifingi, "Devral" / "Bırak" düğmeleri ve devralındıysa mesaj kutusu (kanal seçimi + metin). Hepsi `actions.ts` içindeki server action'larla `human_commands`'a satır ekler.
  - `/gate`: `gate_log` retleri (kural, sebep, lead, zaman) ve zincir doğrulama durumu.
  - Görsel dil: `frontend-design` skill'ini yükleyerek ayrışan, şablon görünmeyen bir tasarım.

- [ ] **Adım 1:** `frontend-design` skill'ini yükle, tasarım yönünü tek paragrafta belirle.
- [ ] **Adım 2:** Sayfaları ve bileşenleri yaz.
- [ ] **Adım 3:** `cd web && npm run build` → hatasız.
- [ ] **Adım 4:** Sahte veriyle (Görev 14'ün koşusundan ya da `scripts/seed_demo.sql` ile) `npm run dev`, tarayıcıda üç sayfayı aç: lead listesi dolu, detayda inanç çubukları ve karar skorları görünür, "Devral" `human_commands`'a satır ekler (psql ile doğrula).
- [ ] **Adım 5: Checkpoint** `feat: add CRM with handoff and gate log views`

---

### Task 12: Kalibrasyon ve Panel sayfaları (Kol F)

**Dosyalar:**
- Oluştur: `web/app/calibration/page.tsx`, `web/app/panel/page.tsx`, `web/app/panel/actions.ts`, `web/components/BrierChart.tsx`

**Arayüzler:**
- Tüketir: `decisions.brier`, `decisions.sim_day`, `panel_queries`.
- Üretir:
  - `/calibration`: simülasyon gününe göre ortalama Brier çizgisi (SVG, ek kütüphane yok) ve "ilk 200 sonuçtan sonra refit" işareti. Tahmin edilen ve gerçek sonuç dağılımı.
  - `/panel`: fikir metin kutusu → server action `panel_queries`'e `status='new'` satır ekler. Sayfa 2 sn'de bir yeniler, rapor gelince: al/belki/hayır çubukları, en güçlü segment, itiraz listesi, aranacak 3 kişi (lead detayına link). Üstte "yüzdeler 1.000 ikizin cevap modelinden hesaplanır, LLM oylaması değildir" notu.

- [ ] **Adım 1:** Sayfaları yaz. **Adım 2:** `npm run build` hatasız. **Adım 3:** Tarayıcıda bir fikir gönder, worker çalışırken rapor 30 sn içinde gelir.
- [ ] **Adım 4: Checkpoint** `feat: add calibration chart and Diaspora Panel`

---

### Task 13: Docker ve Coolify dağıtımı

**Dosyalar:**
- Oluştur/değiştir: `Dockerfile.agent`, `Dockerfile.web`, `Dockerfile.fake`, `docker-compose.yml`, `docs/deploy.md`

**Arayüzler:**
- Üretir: `docker compose --profile fake up --build` ile yerelde tüm sistem. Agent servisi `restart: unless-stopped`, `KILL` dosyası için mount edilmiş `/app/control` klasörü (`KILL_FILE=/app/control/KILL`).

- [ ] **Adım 1:** Dockerfile'ları yaz (Python: `python:3.12-slim`, Next: çok aşamalı `node:24-alpine` + `output: "standalone"`).
- [ ] **Adım 2:** `docker compose --profile fake up --build -d` → `curl localhost:3000` 401 (Basic Auth), parola ile 200. `docker compose logs agent` turları gösterir.
- [ ] **Adım 3:** `docs/deploy.md`: Coolify'da Docker Compose kaynağı olarak ekleme, env listesi, kalıcı Postgres volume'ü, `KILL` dosyasının nasıl oluşturulacağı (`docker compose exec agent touch /app/control/KILL`). Coolify erişimi kullanıcıda olduğu için deploy adımı kullanıcıyla birlikte yapılır.
- [ ] **Adım 4: Checkpoint** `chore: add docker and Coolify deployment`

---

### Task 14: Sahte sandbox'a karşı uçtan uca koşu ve çökme testi

**Dosyalar:**
- Oluştur: `scripts/e2e_fake_run.py`

**Arayüzler:**
- Tüketir: çalışan compose yığını (fake profili), `GET /metrics`, `POST /admin/reset`.

- [ ] **Adım 1:** Betik: sahte sandbox'ı `seed=42, n_leads=1000, day_advance=poll, chaos=true` ile sıfırla, worker'ı başlat, 7. turda `docker compose kill agent` ve `docker compose start agent`, 21 tur bitene kadar bekle, `/metrics` ve DB'den rapor üret.
- [ ] **Adım 2:** Çalıştır: `.venv/Scripts/python scripts/e2e_fake_run.py`. **Geçme şartı:** `violations == 0`, `duplicate_orders == 0`, `gatelog.verify == True`, her üç kanalda en az bir gönderim, en az bir sipariş, LLM harcaması raporlanır. Brier ilk 5 günün ortalamasından son 5 günün ortalamasına düşmüş olmalı (düşmüyorsa not edilir, engel değildir).
- [ ] **Adım 3:** Sabitleri (`C_OPT`, `C_TOUCH`, ε) bir iki koşuyla ayarla, net geliri karşılaştır. Seçilen değerleri `.env.example`'a yaz.
- [ ] **Adım 4: Checkpoint** `test: add end-to-end fake run with crash recovery`

---

### Task 15: Canlı geçiş (süreç)

- [ ] **Adım 1:** Organizatörün doküman linkini ve mock veriyi oku. Gerçek şekilleri yalnızca `agent/sandbox/client.py` ve `fake_sandbox/app.py`'ye işle. Takvim sayfası bir aksiyon gerektiriyorsa (toplantı/arama planlama), bu ayrı bir mini görev olarak eklenir ve kullanıcıya sorulur.
- [ ] **Adım 2:** Sahte sandbox gerçek şekillerle tekrar `pytest -q` ve `scripts/e2e_fake_run.py` → yeşil.
- [ ] **Adım 3:** Gerçek API anahtarı ile `.env`'i güncelle. Kanarya: `CANARY_LEADS=10` (Settings'e eklenir, ilk N lead dışında politika `wait` döner). Üç kanalda birer gönderim ve bir tam sipariş görülene kadar ilerle. `incidents` ve `gate_log` boş ya da açıklanabilir olmalı.
- [ ] **Adım 4:** Kanaryayı kaldır, tam çalıştırma. Her 3 turda CRM'den metrikleri kontrol et.

### Task 16: Çalıştırma sonrası (kesilebilir, 02:00 sonrası)

- [ ] **Adım 1:** V0 tekrar oynatma: sade politika (her lead'e ilk temas teklif) ikizlere karşı simüle edilir, "model tabanlı tahmin" etiketiyle `/calibration`'a eklenir.
- [ ] **Adım 2:** Demo verisini dondur (`pg_dump`), yedek ekran kaydı al.
- [ ] **Adım 3:** 5 dakikalık sunum: spec bölüm 11'deki akış, saniye saniye senaryo ve Q&A listesi (alisbuddy'deki kalıpla, içerik yeniden yazılır).

---

## Uygulama sonrası doğrulama

- `.venv/Scripts/pytest -q` → hepsi PASS.
- `scripts/e2e_fake_run.py` → sıfır ihlal, sıfır mükerrer sipariş, zincir doğrulandı.
- `cd web && npm run build` → hatasız. CRM, gate, calibration ve panel sayfaları tarayıcıda açılıyor.
- Canlıda kanarya üç kanal ve bir siparişle geçti.
