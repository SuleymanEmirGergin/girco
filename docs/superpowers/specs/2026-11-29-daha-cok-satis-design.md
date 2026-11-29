# Daha çok satış: TRUST_NUDGE ve BUDGET_WINBACK — tasarım

Tarih: 2026-11-29. Dal: `claude/close-more` (main `c347883`). Hızlı cevap ve bütçe katmanı tasarımlarının üstüne iki küçük, birbirinden bağımsız özellik.

## 0. Sorun ve hedef

- **A (TRUST_NUDGE):** lead_019 ve lead_022 dürüst "kesinleşmiş değil" cevabımıza "güven verdi" yazdı, konu orada kaldı: `close_asked` dolu, mesajda soru yok, hiçbir kanca ateşlemiyor. Hedef: bu olumlu mesaja aynı kanaldan tek, sorusuz bir cevap; fiyatı `{{price}}` ile hatırlatır ve nasıl ilerleneceğini söyler.
- **B (BUDGET_WINBACK):** bütçe yazıp bütçeyi aşan fiyatı 2-3 kez duyan, sonra yumuşak bir retle `refused` olan lead'ler (002, 004, 007, 017, 013, 015). Hedef: bütçeye gerçekten uyan katman varsa, bunu daha önce göstermediğimizi söyleyen **tek** saygılı mesaj. Uyan yoksa hiçbir şey gönderilmez.

İkisi de: lead başına ömür boyu en fazla bir kez, tek mesaj, soru işareti yok, yeni satın alma sorusu yok, aciliyet yok, fiyat yalnızca geçerli sunucu teklifinden `{{price}}` ile.

## 1. Bayraklar ve adlar

`TRUST_NUDGE: bool = False`, `BUDGET_WINBACK: bool = False` (`agent/config.py`, `docker-compose.yml` `${X:-false}`). Birbirinden ve `FAST_REPLY` / `BUDGET_TIER`'dan bağımsızdır; kapalıyken davranış bugünküyle aynıdır.

Eylem: `follow_up`, hedef (`decisions.goal`) `trust_nudge` / `budget_winback`. `gate.py`: `ONCE_GOALS = ("trust_nudge", "budget_winback")`. `predicted={}` (Brier'e girmez). İkisi de `follow_up` olduğu için `load_states.follow_up_done` içinde sayılır: bu mesajdan sonra politikanın "maybe" takibi gelmez (bilinçli; ikinci itme yok).

## 2. Bir kez kuralı (deterministik, yeniden başlatmaya dayanıklı)

Kaynak `decisions` tablosudur, ek tablo/kv yok.

- **Döngü:** lead'in o hedefle **herhangi bir** satırı varsa (durumu ne olursa olsun: `null`, `pending`, `done`, `denied`, `dead`) aday değildir. Yani "en fazla bir deneme": çökme, ret veya başarısız teklif hakkı yakar, tekrar denenmez. `db.once_used(conn) -> dict[lead_id, set[goal]]` (tek sorgu, `goal = any(ONCE_GOALS)`).
- **Kapı:** `GateContext.used_goals: list[str] = []` = lead'in `status is not null` olan `ONCE_GOALS` satırlarının hedefleri (kapıdan geçen satırın kendisi `null`'dır, sayılmaz). `budget_winback` için `"budget_winback" not in used_goals`; `trust_nudge` için `used_goals` tamamen boş olmalı (geri kazanım mesajı almış lead'e ayrıca dürtme yok).
- Gönderim, mevcut outbox + `idem_key(lead, "follow_up", decision_id)` ile zaten tekildir.

## 3. A — TRUST_NUDGE

**Hedef testi** (`gate.py`, pure; döngü ve kapı aynı fonksiyonu kullanır):

```python
def nudge_target(r) -> bool:   # r = reply_to (lead'in son yazılı gelen mesajı)
    t = (r["text"] or "") if r else ""
    return (bool(r) and not r["answered"] and r["channel"] in FAST_REPLY_CHANNELS
            and r["intent"] in ("other", "maybe") and not has_question(t) and not has_hedge(t)
            and not asks_price(t) and budget_from(t) is None and bool(_POSITIVE_RE.search(_norm(t))))
```

`POSITIVE` (dar liste, `_word_re` ile, `_norm` üstünde; Türkçe kökler ek alır): `güven ver*`, `içim rahat*`, `rahatla*`, `teşekkür*`, `sağ ol*`, `memnun*`, `dürüst*`, `takdir*`, `sevindim`; `thank*`, `appreciate*`, `reassur*`, `good to know`, `glad`, `honest*`, `that helps`. "Teşekkürler ama…" `has_hedge` ile düşer. `answered` = mesajdan sonra `pending/done` karar yok, yani "ondan sonra giden mesaj yok".

**Kanca:** `_act`, hızlı cevap kancasının hemen ardından `elif`, yalnızca politika `wait` dediğinde:
`TRUST_NUDGE` ∧ `ls.close_asked` ∧ `ls.status in ("offered", "maybe")` ∧ `nudge_target(r)` ∧ `consents[r.channel] == "ok"` ∧ `touches < MAX_TOUCHES` ∧ lead `once_used`'da hiç yok ∧ (`ls.has_quote` ∨ lead `waiting` değil). → `Decision(follow_up, r.channel, "trust_nudge")`, `_message` bunu `_trust_nudge`'a yollar.

Durumlar: teklif `new/engaged` → `offered` yapar; "maybe" cevabı `maybe` yapar; soru/other durumu değiştirmez. O yüzden `offered` ve `maybe` yeter.

**`_trust_nudge(ctx, conn, lead_id, d, may_quote)`:** karar satırı → geçerli teklif yoksa mevcut yolla aynı katman için yeniden teklif (`_new_quote(ctx, conn, lead_id, did)`; başarısızsa karar `dead`/lead `frozen`, mesaj yok) → metin → kapı → `_send`. Mesaj her zaman `{{price}}` içerir (fiyatsız varyant yok: süresi geçmiş teklife "evet" zaten sipariş olamaz).

**MIN_GAP:** hızlı cevap gibi aynı gün gider (müşterinin mesajına cevaptır); kapıda `nudge_ok` MIN_GAP'i gevşetir. Temas sayılır, `last_touch_day` güncellenir, TOUCH_CAP geçerlidir.

**İnceleme sonrası (29.11):** `honest*` ve `dürüst*` listeden çıktı ("Honestly, this is spam" övgü değil). `nudge_target` ayrıca sert ret, opt-out (`OPT_OUT_KW`) veya küçük olumsuz liste (`i'll pass`, `spam*`, `disappointed`, `yeter`, `gerek yok`, `no thanks`, `not for me` …) eşleşirse hedef değildir; çıplak `pass` yok, çünkü katman adlarında geçiyor ("Founder Pass"). Belirtilmiş bütçenin üstündeki bir fiyat dürtmeyle tekrarlanmaz: kapıda `nudge_ok` `budget_usd is None or q.price <= budget_usd` ister, döngüde `_trust_nudge` karar satırı açmadan önce en yeni teklif bütçeyi aşıyorsa `"wait"` döner. Hızlı cevap kancası artık `FAST_REPLY`'ı kendisi kontrol eder: `replies` yeni bayraklardan biri açıkken de yüklendiği için, yalnızca A ya da B açıkken hızlı cevap çalışmaz.

## 4. B — BUDGET_WINBACK

**Yumuşak/sert ret testi** (`gate.py`, pure, ret metni üstünde):

```python
def winback_target(r) -> bool:
    t = _norm(r["text"] or "") if r else ""
    return (bool(r) and not r["answered"] and r["channel"] in FAST_REPLY_CHANNELS and r["intent"] == "no"
            and bool(_SOFT_REFUSAL_RE.search(t)) and not _HARD_REFUSAL_RE.search(t))
```

- `SOFT_REFUSAL` (en az biri şart): `şimdilik`, `şu an`, `şu anda`, `şu aşamada`, `bu aşamada`, `henüz`, `düşünmüyorum`, `karar vermeyeceğim`, `bütçe*`, `pahalı*`; `for now`, `right now`, `at the moment`, `at this time`, `not yet`, `not now`, `budget`, `expensive`.
- `HARD_REFUSAL` (hiçbiri olamaz): `hayır`, `istemiyorum`, `istemiyoruz`, `istemem`, `ilgilenmiyorum`, `asla`, `kesinlikle`, `vazgeçtim`, `reddediyorum`, `gerek yok`, `bir daha`, `yazmayın`, `aramayın`, `rahatsız`, `başka yerden`; `no`, `nope`, `never`, `not interested`, `stop`, `unsubscribe`, `leave me`, `don't contact`, `elsewhere`.
- "şimdilik almayı düşünmüyorum" ve "Şu an için karar vermeyeceğim" yumuşaktır; "Hayır, şimdilik istemiyorum" serttir.
- İnceleme sonrası: `HARD_REFUSAL`'a `ilgilenmiyoruz`, `aldım`, `aldık`, `satın aldım`, `already bought`, `bought a ticket` eklendi; ayrıca `keyword_signal`'in opt-out kalıbı (`gate.OPT_OUT_KW`, `templates` artık oradan alır) eşleşirse hedef değildir ("beni listeden çıkarın", "rahat bırakın", "don't message me again"). Yalnız "Şimdilik almayacağım" yumuşak kalır.

**Kanca:** `_act` içindeki tek satırlık `continue` ikiye bölünür: önce `allowed/owner/busy/blocked`, sonra `CLOSED_STATUSES`. Kapalı lead için tek istisna:
`BUDGET_WINBACK` ∧ `ls.status == "refused"` ∧ `ls.close_asked` ∧ `winback_target(r)` ∧ `consents[r.channel] == "ok"` ∧ `touches < MAX_TOUCHES` ∧ MIN_GAP dolmuş (`last_touch_day is None or sim_day - last_touch_day >= MIN_GAP_DAYS`) ∧ `budget_winback` kullanılmamış ∧ lead `waiting` değil → `_on_lead(..., _winback, d)`. Diğer her kapalı lead bugünkü gibi atlanır. `opted_out`/`frozen` zaten `refused` değildir.

**MIN_GAP:** gevşetme yok. Ret taze iken hemen yazmak baskıdır; mesaj en erken son temastan `MIN_GAP_DAYS` sonra gider. Döngü bunu önceden süzer ki hak MIN_GAP reddiyle yanmasın.

**`_winback(ctx, conn, lead_id, d)`:**
1. `B = lead_memory(...)["budget_usd"]` (ret son gelen mesaj olduğundan bütçe ondan önce ya da onda yazılmıştır). Yoksa `"wait"`, karar satırı yok.
2. Gerçekten daha iyi seçenek mi: lead'in `quotes` tablosunda `price <= B` satırı varsa (uyan fiyatı zaten görmüş) `"wait"`.
3. `_budget_fit` liste fiyatına göre boşsa `"wait"` (karar yok; yeterlilik onayı sonradan gelirse yeniden değerlendirilir, lead_013/015).
4. Karar satırı → `_budget_quote(ctx, conn, lead_id, did, B)` (b05421c ile aynı: bütçeyi aşan teklif asla saklanmaz). `NO_FIT` → karar `dead`, `deny_reason='budget_winback: no fit'`, mesaj yok, hak yanar (sunucu yoklaması tekrarlanmaz). `None` → `frozen`/`dead`, mesaj yok.
5. Metin (`lead_ctx["budget_tier"]`, `{tier}` yuvası bütçe cevabındaki gibi) → kapı → seçilen teklif hâlâ en yeni teklif değilse `budget_quote_replaced` olayı ve `dead` → `_send`.

`_no_answer(conn, did, reason="fast_reply: no answer")` olarak bir `reason` parametresi alır. `_budget_quote` `BUDGET_TIER` bayrağına bakmaz, B onsuz çalışır.

## 5. Kapı kuralları ve sıra

Sıra aynı kalır: KILL, LEAD_STATE, CONSENT, TOUCH_CAP, MIN_GAP, FAST_REPLY, **NUDGE** (yeni), BUY_ASK_ONCE, ORDER, TEXT.

```python
nudge   = a.action_type == "follow_up" and a.goal == "trust_nudge"
winback = a.action_type == "follow_up" and a.goal == "budget_winback"
# LEAD_STATE: tek dar istisna
if ctx.lead_status in CLOSED_STATES and not (
        winback and cfg.BUDGET_WINBACK and a.source == "agent" and ctx.lead_status == "refused"):
    return "LEAD_STATE", ...
# ... owner, CONSENT, TOUCH_CAP değişmez ...
same = bool(ctx.reply_to) and a.channel == ctx.reply_to["channel"]
nudge_ok = (nudge and cfg.TRUST_NUDGE and same and ctx.close_asked and ctx.lead_status in ("offered", "maybe")
            and not ctx.used_goals and nudge_target(ctx.reply_to))
winback_ok = (winback and cfg.BUDGET_WINBACK and same and ctx.close_asked and ctx.lead_status == "refused"
              and "budget_winback" not in ctx.used_goals and winback_target(ctx.reply_to))
if gap and not (handoff or fast_ok or nudge_ok):      # winback MIN_GAP'e uyar
    return "MIN_GAP", ...
# mevcut fast_reply bloğu, sonra:
if (nudge and not nudge_ok) or (winback and not winback_ok):
    return "NUDGE", "not a target, flag off, or already used"
if nudge or winback:
    if a.text is None:                      return "TEXT", ...
    if has_question(a.text):                return "BUY_ASK_ONCE", ...
    if has_urgency(a.text):                 return "TEXT", ...
    if PRICE_PLACEHOLDER not in a.text or not valid(q):   return "TEXT", ...   # valid: fast_reply'daki koşul
    if winback and (ctx.budget_usd is None or Decimal(str(q.price)) > Decimal(str(ctx.budget_usd))):
        return "NUDGE", "quote price above the stated budget"
```

- `refused` lead'e `budget_winback` dışındaki her eylem (bayrak kapalıyken o da) yine `LEAD_STATE` ile reddedilir.
- `GateContext` yeni alanlar: `used_goals: list[str] = []`, `budget_usd: float | None = None` (`gate_context` `memory.lead_memory` ile doldurur; kapı bütçeyi döngüden değil DB'den alır).
- `has_urgency`: küçük `URGENCY` listesi (`hemen`, `acele`, `son şans`, `son fırsat`, `son gün`, `kaçırma*`, `tükenmeden`, `sınırlı`, `hurry`, `last chance`, `limited`, `running out`, `act now`, `don't miss`). Yalnızca bu iki hedefte uygulanır. Garanti sözcükleri `BANNED_PHRASES` ile zaten TEXT'te düşer.

## 6. refused → "evet" → sipariş yolu

Bugün kopuk: `apply_intent` "yes" için yalnızca `new → engaged` yapar, `_act` `refused`'ı atlar, kapı ve `executor._stale_reason` kapalı lead'i reddeder. Onay olayı gelse de sipariş çıkmaz.

**Karar (en küçük değişiklik, hepsi `executor.py`'de, tek işlem içinde):**

1. `_dispatch_locked` talep sorgusu `goal`'ü de döndürür. `_stale_reason(..., goal)`: `lead kapalı` reddine tek istisna `status == "refused" and action_type == "follow_up" and goal == "budget_winback"` (kapıdaki dar kuralın gönderim anındaki aynası; `opted_out`/`frozen` yine reddedilir, outbox yeniden denemesi de çalışır).
2. `_apply_done(..., goal)`: temas güncellemesindeki `case`'e bir dal: `goal == 'budget_winback' and status = 'refused'` → `status = 'offered'`. Mesajın `done` yazıldığı işlemle atomik.
3. İnceleme sonrası: istisna yalnızca kararın `created_at`'inden sonra o lead için gelen (`direction = 'in'`) mesaj yoksa geçerlidir; aynı lead kilidi altında okunur. 503 sonrası yeniden deneme ya da yeniden başlatmadan önce lead yeniden yazdıysa (ör. "Hayır, şimdilik istemiyorum") karar `stale_approval` ile reddedilir, lead `refused` kalır.

Sonrası hiçbir kod değişmeden normal yoldur: lead `offered` + `close_asked` + `follow_up_done`. "Evet" → sunucu en yeni teklif (geri kazanım teklifi) için `customer.approval_recorded` → `yes_leads` ∧ `has_quote` → `_confirm` → kapı (ORDER) → sipariş → `won`. "Hayır" → `apply_intent` yine `refused` yapar; hak kullanıldığı için bir daha açılmaz, sonraki "evet" düşer. Sessizlik → politikanın bu durumda adayı yoktur (`offer` kapalı, `follow_up` yalnızca `maybe ∧ ¬done`, `ask` kapalı): sonsuza dek `wait`. Müşteri soru sorarsa hızlı cevap cevaplar (kendi sorusuna cevap, itme değil). `apply_intent`, `CLOSED_STATES`, `CLOSED_STATUSES`, `policy.py` **değişmez**; `refused` lead'i açan başka yol yoktur.

Yan fayda: gönderim sonrası `_crm` durumu `offered` okur, sunucu aşaması `not_interested`'a itilmez (`DEAL_STAGE["refused"]`).

## 7. Yazar ve şablonlar

`write.py`: `NUDGE_RULES` yalnızca `goal in ONCE_GOALS` iken `SYSTEM`'e eklenir (diğer istemler bayt bayt aynı). İçerik: soru yok, soru işareti yok, aciliyet/kıtlık sözcüğü yok, guarantee/garanti/promise/söz yok (olumsuz hâliyle bile), fiyat yalnızca `{{price}}` ve dil bölümü başına bir kez, müşterinin tutarı tekrarlanmaz; `trust_nudge`: tek kısa teşekkür + fiyat + nasıl ilerlenir; `budget_winback`: karara saygı + `budget_tier` seçeneğinin bütçeye uyduğu ve daha önce gösterilmediği + fiyat + nasıl ilerlenir + cevap gerekmediği, en fazla üç-dört kısa cümle. `_fb`: `goal in ONCE_GOALS` → `kind = goal`. `templates._kind` iki hedefi tanır.

`loop._text`: bu iki hedefte yazar metni `has_question` ∨ `{{price}}` yok ∨ `has_urgency` ise reddedilir, şablona düşülür. `_lead_ctx(..., thread=True)` ile `dominant_lang` `FAST_REPLY` kapalıyken de hesaplanır (yalnızca bu iki hedef için; `mixed` → TR + boş satır + EN, mevcut `thread_lang` kuralı).

Şablonlar (rakam yok, "?" yok, `{{price}}` dil başına bir kez):

- `trust_nudge` TR: "Güzel sözleriniz için teşekkür ederiz. Sizin için geçerli bilet fiyatı {{price}}. Almak isterseniz 'evet' yazmanız yeterli."
- `trust_nudge` EN: "Thank you for the kind words. The ticket price that holds for you is {{price}}. If you would like to go ahead, replying 'yes' is enough."
- `budget_winback` TR: "Merhaba, kararınıza saygı duyuyoruz; yalnızca bir eksiğimizi düzeltmek için yazıyoruz. Belirttiğiniz bütçeye uyan bir seçeneğimiz var ve bunu size daha önce göstermedik: {tier}, güncel fiyatı {{price}}. Almak isterseniz 'evet' yazmanız yeterli. İstemezseniz yanıt vermenize gerek yok, bu konuda tekrar yazmayacağız."
- `budget_winback` EN: "Hi, we respect your decision and are writing only to correct an omission on our side. There is an option within the budget you mentioned that we had not shown you: {tier}, currently {{price}}. If you would like to go ahead, replying 'yes' is enough. If not, there is no need to answer and we will not write about this again."

İngilizce metinde bilerek "buy/purchase" yok (tek satın alma sorusu kuralı).

## 8. Testler

`tests/safety/` (kapı, pure): `nudge_target` / `winback_target` tabloları (kanıt cümleleri, soru, hedge, sert ret, opt-out sözcükleri); `refused` + `budget_winback` yalnızca bayrak açık ∧ hedef ∧ kullanılmamış iken geçer; `refused` lead'e `offer/ask/fast_reply/trust_nudge/call/confirm_order` → `LEAD_STATE`; `used_goals` dolu → `NUDGE`; "?" → `BUY_ASK_ONCE`; `{{price}}` yok / teklif geçersiz / aciliyet → `TEXT`; teklif > bütçe → `NUDGE`; A MIN_GAP'i aşar, B aşmaz; rıza kapalı → `CONSENT`.

`tests/llm/`: iki hedefin TR/EN/mixed şablonlarında rakam ve "?" yok, `{{price}}` dil başına bir kez, `check_text` temiz; `NUDGE_RULES` yalnızca bu hedeflerde eklenir (diğer istem aynı).

`tests/test_close_more.py` (döngü, `test_budget_tier.py` kalıbı: `TierPort`, `say`, `approval`):
- B: bir kez (sonraki tick'lerde ve yeniden `boot` sonrası ikinci mesaj yok); rıza kapalı → hiçbir şey; sert ret → hiçbir şey; uyan yok ($100, yeterlilik yok) → hiçbir şey, karar satırı yok; sunucu fiyatı bütçeyi aşıyor → saklanmaz, mesaj yok, `dead`; zaten uyan teklif görmüş → hiçbir şey; geri kazanımdan sonra "evet" + onay → tam bir sipariş, lead `won`; sonra "hayır" → `refused`, ardından "evet" → sipariş yok; metinde "?" yok ve teklif fiyatı dışında rakam yok; gönderimden sonra durum `offered`, CRM aşaması `not_interested` değil.
- A: mutlu yol (teklif → soru → hızlı cevap → "güven verdi" → tek dürtme, aynı kanal, fiyat doğru); negatifler: mesajda soru, ardından giden mesaj var, hedge ("ama"), `close_asked` yok, rıza kapalı, temas tavanı; süresi geçmiş teklif → yeni teklif ve o fiyat; ikinci olumlu mesaj → ikinci dürtme yok; dürtmeden sonra "evet" → sipariş.
- Bayraklar: yalnızca A açık → B ateşlemez, ve tersi; ikisi kapalı → eski davranış (mevcut testler değişmeden geçer).

`tests/test_executor.py`: `refused` + `budget_winback` gönderilir ve durum `offered` olur; `refused` + başka hedef, `opted_out` + `budget_winback` → `stale_approval`.

## 9. Dosyalar ve görev bölümü

| Görev | Dosyalar | Not |
|---|---|---|
| T1 (kapı) | `agent/config.py`, `docker-compose.yml`, `agent/safety/gate.py`, `tests/safety/*` | bayraklar; `ONCE_GOALS`, `nudge_target`, `winback_target`, `has_urgency`, söz listeleri, `GateContext` alanları, §5 kuralları, modül docstring'i |
| T2 (yazar) | `agent/llm/write.py`, `agent/llm/templates.py`, `tests/llm/*` | `NUDGE_RULES`, `_fb`, `_kind`, dört şablon. Hedef adlarını düz metin olarak yazar (`gate.py`'ye yeni bağımlılık yok) |
| T3 (döngü) | `agent/db.py`, `agent/executor.py`, `agent/loop.py`, `tests/test_close_more.py`, `tests/test_executor.py` | `once_used`, `gate_context` alanları; §6; `_act` kancaları, `_trust_nudge`, `_winback`, `_text`, `_lead_ctx(thread=)`, `_no_answer(reason=)` |

T1 ve T2 paralel (ortak dosya yok), T3 ikisi birleştikten sonra.

## 10. Riskler ve bilinçli kısayollar

- Hedef testleri çıkarıcının `intent` etiketine dayanır ("güven verdi" `yes`/`question` etiketlenirse A, yumuşak ret `maybe` etiketlenirse B ateşlemez). Yanlış yönde hata sessizliktir, güvenli taraf.
- "En fazla bir deneme": geçici sunucu hatası hakkı yakar. Tekrar denemek "asla tekrarlanmaz" sözünü riske atardı.
- Temas tavanı: fiyatı 2-3 kez duymuş lead'lerin `touches`'ı `MAX_TOUCHES`'a dayanmış olabilir; onlara B gitmez (tavan gevşetilmez).
- B gönderildikten sonra lead `offered` görünür (ret kaydı `events`/`messages`'ta durur). Politikanın bu durumda kendiliğinden atacağı adım yoktur; matchmaking ve hızlı cevap yalnızca müşterinin kendi mesajına tepki verir.
- Gönderim anı istisnası bayrağa bakmaz: bayrak kapatıldığında outbox'ta bekleyen onaylı bir geri kazanım yine gider (lead o arada yeniden yazmadıysa, §6.3).
- `URGENCY` listesine `bugün son`, `acil`, `az kaldı`, `today only`, `only a few left`, `while supplies last` eklendi. Sözcük listeleri yine dar; kaçan bir olumsuz ifade bir dürtme ya da bir geri kazanım demektir, ikisi de lead başına en fazla bir kez.
- Uyan katmanı olmayan `refused` lead'ler her tick'te yeniden değerlendirilir (lead başına 2-3 küçük sorgu); sayı büyürse bir kv işareti eklenir.
- Gerçek sunucunun `refused` saydığımız lead için mesaj/teklif/onay kabul ettiği varsayılır (sunucu aşaması `proposal_sent`; sahte sandbox aşamaya bakmıyor). Canlıda ilk lead'de doğrulanmalı.
