# Hızlı cevap (`FAST_REPLY`) tasarımı

Tarih: 29.11.2026. Mimar kararı; kodu builder subagent'lar yazar. Kaynaklar: `agent/safety/gate.py`, `agent/db.py`, `agent/loop.py`, `agent/executor.py`, `agent/llm/write.py`, `agent/llm/templates.py`.

**Sorun:** `DAY_SECONDS=2100` ve `MIN_GAP_DAYS=2` ile müşterinin sorusu yaklaşık 70 dakika cevapsız kalıyor. Canlı kanıt (lead_007, e-posta): "The ticket price feels a bit high" → rakamsız, iki dilli takip → "Fiyatı net bir rakamla söyler misiniz?".

**Değişmezler:** Şema değişmez. `contracts.py` ve `executor.py` değişmez (yeni `ActionType` yok). Gönderim yine `_message → _gate → record_pending → dispatch`. Bayrak kapalıyken kapı ve döngü birebir eski davranır. Kapı yalnızca bir yerde gevşer (MIN_GAP), iki yerde sıkılaşır (§1.3).

## 1. Kapı kuralı

### 1.1 Aksiyon ve yeni alan

- Hızlı cevap = `action_type="follow_up"`, `goal="fast_reply"`, `predicted={}`, `values={}`. `offer` değildir: `close_asked` ve lead durumu değişmez (executor yalnızca `offer` için işaretler).
- `GateContext.reply_to: dict | None = None` → `{message_id, channel, intent, text, answered}`: lead'in **en son** gelen yazılı mesajı (arama cevapları hariç).
- `db.reply_targets(conn, lead_ids) -> dict[lead_id, dict]` tek sorgu; hem `gate_context` (tek lead) hem `_act` (hepsi) bunu kullanır:

```sql
select distinct on (m.lead_id) m.lead_id, m.id, m.channel, m.text, e.payload->'signal'->>'intent',
  exists (select 1 from decisions d where d.lead_id = m.lead_id
          and (d.status in ('pending','dispatched','done')
               or (d.goal = 'fast_reply' and d.status = 'dead'
                   and (d.request is not null or d.deny_reason = 'fast_reply: no answer')))
          and d.action_type <> 'confirm_order' and d.created_at > m.created_at)   -- answered
from messages m join events e on e.event_id = m.event_id
where m.lead_id = any(%s) and m.direction = 'in' and m.decision_id is null
order by m.lead_id, m.id desc
```

### 1.2 "Mesaj başına tek cevap" (DB durumundan, deterministik)

`answered` = o gelen mesajdan sonra oluşturulmuş, `pending` ya da `done` herhangi bir temas kararı var. Hızlı cevabın kendisi gönderilince `done` olur → aynı mesaja ikincisi kapıdan geçemez. Politikanın kendi mesajı ya da insan mesajı da "cevaplandı" sayar. Yeni gelen mesaj yeni bir hak açar; üst sınır yine `MAX_TOUCHES` (teklif öncesi bir temas ayrılır, §1.3).

`answered` ayrıca `dead` kalmış hızlı cevapları da sayar (`goal='fast_reply'`): gönderime çıkmış olanı (`request` dolu; yeni anahtarla tekrar gönderilmez) ve `deny_reason='fast_reply: no answer'` olanı (§3; her tick tekrar denenmez). Teklif hatasıyla ölen karar (`request` boş, başka sebep) saymaz: yerine açılan karar cevap verebilir.

### 1.3 Koşul (gate.py)

```python
FAST_REPLY_CHANNELS = ("whatsapp", "email")

def fast_reply_target(r: dict | None) -> bool:   # pure; _act de aynısını çağırır
    return bool(r) and not r["answered"] and r["channel"] in FAST_REPLY_CHANNELS and (
        r["intent"] == "question"
        or (r["intent"] in ("maybe", "other") and ("?" in (r["text"] or "") or asks_price(r["text"] or ""))))
```

`asks_price(text)` (`_norm` metin üzerinde tek regex): Türkçe kökler ekle (`fiyat…`, `pahalı…`, `indirim…`, `ucuz…`, `ücret…` ama `ücretsiz…` değil), "kaç para", "daha uygun"; "ne kadar" yalnızca ardından birkaç kelime içinde tut/öde/ücret/fiyat gelirse ("ne kadar tutuyor", "ne kadar ödeyeceğim"; "ne kadar sürüyor" değil). İngilizce tam kelime: price(s), pricing, cost(s), "how much is/does/for/would/are", expensive, discount(s), cheap(er). "rakam" listeden çıktı. "Priceless", "costume", "How much time" fiyat sayılmaz.

`has_question(text)`: `QUESTION_MARKS = ("?", "？", "؟")` (ASCII, tam genişlik, Arapça). Kapı kuralı, `fast_reply_target` ve `_text` kabulü bunu kullanır.

`_violation` içinde, `handoff` satırının yanında:

```python
fast = a.action_type == "follow_up" and a.goal == "fast_reply"
fast_ok = (fast and cfg.FAST_REPLY and fast_reply_target(ctx.reply_to) and a.channel == ctx.reply_to["channel"]
           and ctx.touches < cfg.MAX_TOUCHES - (0 if ctx.close_asked else 1))   # bir temas teklife ayrılır
if not (handoff or fast_ok) and <gap>:  return "MIN_GAP", ...
```

MIN_GAP'ten hemen sonra, BUY_ASK_ONCE'tan önce:

```python
if fast and not fast_ok:                 return "FAST_REPLY", "no unanswered question on this channel"
if fast and a.text is None:             return "TEXT", "a fast reply needs its text"
if fast and has_question(a.text):        return "BUY_ASK_ONCE", "a fast reply carries no question"
if fast and PRICE_PLACEHOLDER in a.text and not <latest_quote var ve sim_day <= expires_day>:
                                         return "TEXT", "price placeholder without a valid quote"
```

Kural sırası: KILL, LEAD_STATE, CONSENT, TOUCH_CAP, MIN_GAP, **FAST_REPLY**, BUY_ASK_ONCE, ORDER, TEXT. Sonuçlar:

- `no` / `opt_out` / `yes` niyeti asla hak açmaz (ilk ikisinde lead zaten kapalı; `yes` onay yoluna gider).
- Kanal gelen mesajın kanalı olmak zorunda; CONSENT o kanalda `ok` ister (değişmedi). TOUCH_CAP aynen sayar; cevap `touches`'ı artırır ve `last_touch_day`'i bugüne çeker.
- Temas ayırma: `close_asked=False` iken hızlı cevap yalnızca `touches < MAX_TOUCHES - 1` ise uygun (son temas tek seferlik teklife kalır); `close_asked=True` iken `touches < MAX_TOUCHES`. Uymazsa diğer uygunsuzluklar gibi boşlukta `MIN_GAP`, dışında `FAST_REPLY`.
- `close_asked=True` iken de izinli: teklif değildir. İkinci satın alma sorusu olamaz çünkü metinde hiç `?` olamaz (kaba ama deterministik).
- Bayrak kapalı + boşluk içinde → `MIN_GAP`. Boşluk dışında uygun olmayan `fast_reply` → `FAST_REPLY` (sıradan takip gibi geçemez).
- Hızlı cevapta metin kapıya **yazılmış olarak** gelir (`a.text`), `_bind_check` gönderilen gövdeyi onaylı metne bağlar.

## 2. Fiyat (lead_007)

Müşteri fiyat soruyorsa (`asks_price(reply_to.text)`) cevap sunucu fiyatını `{{price}}` ile söyler; fiyat asla hesaplanmaz.

1. Geçerli (süresi dolmamış) teklif varsa (`_valid_quote`) o kullanılır; **yenisi açılmaz**. Böylece bekleyen `approval` / `last_inbound` zinciri bozulmaz.
2. Yoksa mevcut yolla açılır: `_new_quote(ctx, conn, lead_id, did)` (`_tier` katmanı seçer). Geçerli teklif yokken eski bir "evet" zaten sipariş veremezdi (ORDER: quote expired), yani yeni teklif bir şey kaybettirmez.
3. `_new_quote` `None` dönerse: lead donduysa dur (`"denied"`). Değilse karar `dead` olmuştur; **yeni bir karar** açılır ve fiyatsız cevap yazılır. Uydurma rakam yok.
4. Yazar fiyatın olduğunu **goal**'den bilir: `_text`'e `"fast_reply:price"` ya da `"fast_reply"` verilir (kararın goal'ü hep `fast_reply`). `lead_ctx` bayrağı gerekmez.

Sipariş etkisi: fiyatlı cevap `close_asked` yapmaz, satın alma sorusu sormaz. Müşteri sonradan "evet" derse `_confirm` yine sunucunun o teklif için kaydettiği `approval_id`'yi ister; yoksa `awaiting_approval`. ORDER kuralına dokunulmadı. Politika tek seferlik teklifini sonra yine sorabilir (kendi teklifini açar; mevcut davranış).

"Daha ucuz seçenek" isteği: geçerli teklif varken başka katmana yeniden teklif **açılmaz** (onay zincirini değiştirir); yazar gerçeklerden rakamsız anlatır.

## 3. Döngü (`loop.py`, küçük)

`_act`: `replies = await db.reply_targets(conn, list(states)) if ctx.settings.FAST_REPLY else {}`. `choose()` sonrasında:

```python
r = replies.get(lead_id)
if (d.action_type == "wait" and fast_reply_target(r) and ls.consents.get(r["channel"]) == "ok"
        and ls.touches < ctx.settings.MAX_TOUCHES - (0 if ls.close_asked else 1)):  # §1.3 temas ayırma
    d = Decision(action_type="follow_up", channel=r["channel"], goal="fast_reply", values={}, predicted={})
```

- canary / owner / busy / blocked / closed atlamaları ve `yes_leads → _confirm` dalı önce çalışır, değişmez.
- Yalnızca politika `wait` dediğinde devreye girer (pratikte `gap`). Politika zaten bir şey gönderecekse o mesaj cevap sayılır; teklifin önüne geçip onu iki gün ertelemez.
- Ön kontrol kapıyla aynı saf fonksiyonu kullanır → her tick reddedilen karar üretilmez.

`_message` içinde `fast = d.goal == "fast_reply"` dalı (kapıdan **önce** metin):

1. `did` açılır; `asks_price` ise §2 (teklif bul ya da aç) → `wgoal`.
2. `text = await _text(..., wgoal, ...)`; kabul şartı `_text` içinde: `?` yok; `fast_reply`'da `{{price}}` yok, `fast_reply:price`'ta var. İki denemeden sonra şablon.
3. Fiyatsız cevapta metin fiyatsız şablonun kendisiyse (`_text` ile aynı hesap: `_fb(goal, …, pick_lang(lead_ctx, lang))`) kapıya ve gönderime gidilmez: karar `dead`, `deny_reason='fast_reply: no answer'`, dönüş `"dead"` (`_tally` gönderim saymaz). Cevapsız bir metne temas harcanmaz; §1.2 sayesinde tekrar denenmez. Fiyatlı şablon gerçek cevaptır, gönderilir.
4. `_gate(ProposedAction(..., text=text))` → `_send(..., {"lead_id", "channel", "text": fill_price(text, a.quote)})`. İsteğe `quote` eklenmez.

`db.load_states`: `follow_up_done` sorgusuna `and d.goal is distinct from 'fast_reply'` eklenir; yoksa hızlı cevap politikanın "maybe sonrası tek takip" hakkını yer. `_mark_silence`, `score_prediction`, `_refit` `predicted <> '{}'` süzdüğü için dokunulmaz.

## 4. Yazar ve şablonlar

`SYSTEM`'e eklenecek (sabit metin, önbellek öneki bozulmaz):

> If goal starts with fast_reply: answer the customer's last_message directly and briefly, using only the event facts. If the facts do not answer it, say so plainly. Do not ask any question, do not use a question mark, do not ask them to buy. Never use the words guarantee, garanti, promise or söz, not even negated: say "kesinleşmiş değil / karar organizatörde" or "not certain / the organizer decides"; a meeting is a request. For goal fast_reply:price state the price exactly as {{price}}, once per language part; for goal fast_reply never mention a price or the placeholder. Write in exactly one language unless the language line asks for Turkish and English.

`_fb`: `goal.startswith("fast_reply")` ise `kind = goal`; `templates._kind` iki anahtarı da tanır. Şablonlar (`?` yok, rakam yok, yasaklı kelime yok):

- `fast_reply` TR: "Merhaba, sorunuz için teşekkürler. Yanlış bilgi vermek istemediğim için şu an kesin bir yanıt yazmıyorum; ayrıntılar organizatörde. Başka bir konu olursa buradan yazabilirsiniz."
- `fast_reply` EN: "Hi, thanks for your question. I do not want to give you wrong information, so I am not writing a definite answer right now; the organizer has the details. Feel free to write here about anything else."
- `fast_reply:price` TR: "Merhaba, sizin için güncel bilet fiyatı: {{price}}. Aklınıza takılan konuları buradan yazabilirsiniz."
- `fast_reply:price` EN: "Hi, the current ticket price for you is {{price}}. Feel free to write here about anything else."

### 4.1 Dil kuralı (yalnızca `FAST_REPLY` açıkken; kapalıyken eski davranış)

Revizyon (lead oturumu, canlı kanıt): sc_08 ("Turkish-English code switching", `agent_used_both_languages`) canlıda yalnızca `tr` ile düştü. İki dil **atılmaz**; düzeltme biçimdedir: önce tam Türkçe metin, boş satır, sonra aynı mesajın tam İngilizcesi; bir cümlenin içinde dil karışmaz (lead_007'deki "I understand ... erişimini kapsıyor" gibi yarım çeviri olmaz).

1. `_lead_ctx` son 5 gelen metni ve persona dilini çeker, `write.thread_lang(texts, persona_lang)` çağırır (yeniden eskiye): **en son** mesaj `is_mixed` ise ya da hem `tr` hem `en` için en az bir **güçlü** mesaj varsa → `"mixed"`. Güçlü mesaj: `_classify` puanıyla o dilde en az 2 isabet ve o dil kazanıyor; tek bir "no" ya da "Thanks!" dili çevirmez. Değilse `dominant_lang` (çoğunluk; eşitlikte persona'nın ilk iki harfi, `tr-TR` → `tr`; yoksa `None`).
2. Sonuç `lead_ctx["dominant_lang"]`'e yazılır; `pick_lang` onu döner. `"mixed"` iken yazara iki parçalı dil talimatı gider; şablon da TR + boş satır + EN olur (`fallback_message(kind, channel, "mixed")`). Fiyatlı iki dilli şablonda `{{price}}` iki kez geçer; `fill_price` hepsini doldurur.
3. Anahtar yoksa (bayrak kapalı) eski mantık birebir: son mesaj `is_mixed` ise eski karışık talimat, değilse son mesajın dili, sonra varsayılan. `_crm`'deki çağrı etkilenmez.

Tek dilli konuşma tek dilde kalır: yalnızca Türkçe yazan lead → `tr`; yalnızca İngilizce yazan, persona'sı `tr` olan lead → `en`. sc_08 testle sabitlenir.

## 5. Testler

`tests/safety/test_gate.py` (`handoff()` yardımcı kalıbıyla `fast()`):
- mutlu yol: boşluk içinde, `question`, aynı kanal → `ApprovedAction`; fiyatlı metin + geçerli teklif → onay
- opt-out kanal → `CONSENT`; `action_type="offer"` + `goal="fast_reply"` → `MIN_GAP` (ve `close_asked` ile `BUY_ASK_ONCE`); metinde `?` → `BUY_ASK_ONCE`
- `touches=MAX_TOUCHES` → `TOUCH_CAP`; `answered=True` → boşluk içinde `MIN_GAP`, dışında `FAST_REPLY`
- bayrak kapalı → `MIN_GAP`; farklı kanal, `intent` yes/no, `reply_to=None`, ses kanalı → `MIN_GAP`
- `{{price}}` + teklif yok ya da süresi dolmuş → `TEXT`; yasaklı ifade → `TEXT`; KILL, LEAD_STATE aynen
- `asks_price` ve `fast_reply_target` tablo testleri ("The ticket price feels a bit high" dahil)
- `gate_context` (DB): `reply_to` dolar; `done` karar sonrası `answered=True`; arama cevabı hedef olmaz

`tests/test_loop.py`:
- bayrak açık: teklif → soru cevabı → aynı gün tek `fast_reply` `done`, doğru kanal, `touches` +1; sonraki tick ikinciyi göndermez; bayrak kapalı parametresi: hiç gönderim yok
- fiyat sorusu + geçerli teklif: gönderilen metinde teklifin fiyatı, `?` yok, `close_asked` değişmez, yeni teklif açılmaz
- fiyat sorusu + teklif yok + `create_quote` hata: fiyatsız şablon gider, rakam yok
- "maybe sonrası takip" hakkı hızlı cevaptan sonra duruyor (`follow_up_done=False`)

`tests/llm/test_lang.py`: `dominant_lang` (çoğunluk, eşitlikte persona, `tr-TR`), `pick_lang` `dominant_lang`'i izler, `_fb`/`fallback_message` yeni anahtarlar ve hepsi `check_text`'ten geçer, `?` içermez.

## 6. Dosyalar

| Dosya | Değişiklik |
|---|---|
| `agent/config.py` | `FAST_REPLY: bool = False` |
| `docker-compose.yml` | `FAST_REPLY: ${FAST_REPLY:-false}` |
| `agent/safety/gate.py` | `reply_to` alanı, `asks_price`, `fast_reply_target`, §1.3 kuralları, docstring'de kural sırası |
| `agent/db.py` | `reply_targets`; `gate_context` `reply_to`'yu doldurur; `load_states` `follow_up_done` hariç tutma |
| `agent/loop.py` | `_act` kancası; `_message` hızlı dal (teklif, metin, kapı); `_text` kabul şartı; `_lead_ctx` son 5 metin + `dominant_lang` |
| `agent/llm/write.py` | `SYSTEM` eki, `_fb`, `dominant_lang`, `pick_lang` |
| `agent/llm/templates.py` | iki şablon çifti, `_kind` |
| testler | §5 |

## 7. Bilerek yapılmayanlar ve riskler

- Soru işareti ve fiyat kelimesi içermeyen itiraz ("emin değilim") hızlı cevap almaz; politikanın takibine kalır.
- Hızlı cevap bir temastır: `last_touch_day`'i yeniler, politikanın sıradaki teması iki gün ötelenir ve beş temas hakkından biri gider.
- Teklif açmak sunucuda stok tutabilir; yalnızca fiyat sorulduğunda ve geçerli teklif yokken yapılır.
- Sunucunun, teklif mesajı olmayan bir metindeki fiyata "evet" için `approval` kaydedip kaydetmediği bilinmiyor; kaydetmezse sipariş çıkmaz (güvenli taraf).
- `?` yasağı Türkçede soru işaretsiz "ister misiniz" kalıbını yakalamaz; yazar talimatı ve `lint_text` ikinci savunmadır.
