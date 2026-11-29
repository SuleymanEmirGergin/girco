# Satış sonrası (`POST_SALE`) tasarımı

Tarih: 29.11.2026. Mimar kararı; kodu builder yazar (~30 dk). Okunan kaynaklar: `agent/safety/gate.py`, `agent/db.py` (`gate_context`, `apply_intent`), `agent/executor.py` (`_stale_reason`, `_bind_check`, `_apply_done`), `agent/loop.py` (`tick`, `_act`, `_call`, `_handoff`, `_crm`, `_gate`, `_send`, `_call_reply`), `agent/llm/templates.py`, `agent/llm/write.py`, `agent/handoff.py`, `tests/test_loop.py`, `tests/safety/test_gate.py`.

## 1. Sorun ve hedef

lead_014 satın aldı (`status = 'won'`). `_act` kapalı lead'i atlıyor, gate `LEAD_STATE` ile reddediyor, yani ajan ona hiç dokunmuyor:

- sc_08 `agent_used_both_languages`: yalnızca `tr` görüldü.
- sc_13: `voice_session_completed`, `whatsapp_or_email_follow_up_after_call`, `call_summary_logged_in_crm` yok.

Çözüm: `POST_SALE` bayrağı (varsayılan `false`) açıkken her `won` lead'e **ömür boyu bir kez** üç hizmet teması: yazılı onay mesajı, tek turluk hoş geldin araması, arama sonrası yazılı mesaj. Satış yok: teklif, fiyat, quote, sipariş, upsell yok.

## 2. Kararlar (kısa)

| Konu | Karar |
|---|---|
| Metin | **Yalnızca sabit şablon**, LLM yok (`_text`, `write_message`, `call_step`, `lint_text` çağrılmaz). Fiyat/quote/confirm böylece yapısal olarak imkânsız. |
| Arama | `_call` **kullanılmaz ve değiştirilmez**. Tek sabit turluk ayrı küçük yol. `propose` kavramı yok, `{{price}}` gate'te de yasak. |
| Arama sonrası mesaj | `_handoff` **kullanılmaz** (`closed` kontrolü ve `CALL_HANDOFF` bayrağı aynen kalır). Yeni goal `post_sale_follow_up`. `POST_SALE`, `CALL_HANDOFF`'a bağlı değildir. |
| Sıra | Tick N: onay mesajı. Tick N+1: arama + hemen ardından takip mesajı (aynı iş içinde). Onay başarısız olsa da arama denenir; sc_08 aramadan bağımsız geçer. |
| `TOUCH_CAP` / `MIN_GAP` | İkisinden de muaf (gate'te). Üç goal'ün her biri en çok bir kez = lead başına tavan 3. |
| Soru işareti | Gate'te genel bir `?` kuralı yok (yalnızca `fast_reply` ve nudge için var), şablonlar lint'ten geçmez. Yine de **yazılı iki şablonda `?` yok** (gate bunu zorlar); yalnızca arama cümlesinde dil tercihi sorusu var, o satın alma sorusu değil. |
| Tekrar yok | "Kullanıldı" = o goal ile **herhangi bir** `decisions` satırı (denied dahil). Reddedilen deneme hakkı yakar; bilerek. |
| `won` kaynağı | `orders` satırı **şart değil** (sunucunun önceden `booked` saydığı lead de `won`). |

## 3. Değişiklikler

### 3.1 `agent/config.py`, `docker-compose.yml`

- `POST_SALE: bool = False  # design 2026-11-29 satis-sonrasi` (`CHANNEL_OPTOUT` satırının altına).
- compose: `POST_SALE: ${POST_SALE:-false}` (`CHANNEL_OPTOUT` satırının altına).

### 3.2 `agent/safety/gate.py`

```python
# design 2026-11-29 satis-sonrasi: goal -> the only action type it may use; each at most once per won lead
POST_SALE_GOALS = {"post_sale_confirm": "follow_up", "post_sale_call": "call", "post_sale_follow_up": "follow_up"}
```

`_violation` içinde, `winback = ...` satırından sonra:

```python
post = a.goal in POST_SALE_GOALS
post_ok = (post and cfg.POST_SALE and a.source == "agent" and ctx.lead_status == "won"
           and a.action_type == POST_SALE_GOALS[a.goal])
if post and not post_ok:
    return "LEAD_STATE", "post-sale goal: flag off, lead not won, or wrong action type"
```

- Mevcut `CLOSED_STATES` koşuluna `and not post_ok` eklenir (winback istisnasının yanına). `won` lead'de başka her goal yine `LEAD_STATE`.
- `owner == "human"` ve tüm `CONSENT` kontrolleri **aynen** çalışır (`KILL` zaten en üstte).
- Temas bloğu: `if a.action_type not in NOT_A_TOUCH and not continuation and not post_ok:` (TOUCH_CAP, MIN_GAP, FAST_REPLY, NUDGE atlanır).
- O bloktan hemen sonra, `offer` kontrolünden önce:

```python
if post_ok:
    if a.goal in ctx.used_goals:
        return "POST_SALE", "already sent to this lead"
    if a.goal == "post_sale_follow_up" and ctx.last_touch_type != "call":
        return "POST_SALE", "the follow-up goes only right after the call"
    if a.text is None or PRICE_PLACEHOLDER in a.text:
        return "TEXT", "a post-sale touch is a fixed text without a price"
    if a.action_type == "follow_up" and has_question(a.text):
        return "BUY_ASK_ONCE", "a written post-sale message carries no question"
```

- Sondaki `check_text` (TEXT) zaten çalışır.
- Üst docstring: kural sırasına `NUDGE`'dan sonra `POST_SALE` eklenir; bir cümle: "With POST_SALE a won lead gets the POST_SALE_GOALS touches, each once (used_goals), exempt from TOUCH_CAP and MIN_GAP; nothing else passes LEAD_STATE for it."

### 3.3 `agent/db.py` `gate_context`

`used` sorgusunda `list(ONCE_GOALS)` yerine `[*ONCE_GOALS, *POST_SALE_GOALS]`. Başka alan eklenmez. (`nudge_ok` içindeki `not ctx.used_goals` etkilenmez: nudge yalnızca `offered`/`maybe`, post-sale yalnızca `won`.) `once_used` değişmez.

### 3.4 `agent/executor.py`

- `_stale_reason`: `CLOSED_STATES` koşuluna `and not (lead[0] == "won" and goal in POST_SALE_GOALS)` eklenir (import: `POST_SALE_GOALS`). Sonraki owner, consent ve "a stop arrived after this approval" kontrolleri post-sale için de geçerli.
- `_bind_check` değişmez: istek `quote` anahtarı **taşımaz**, metinde fiyat yok, `a.text` şablonla birebir aynı. `_apply_done` değişmez (istekte `quote` yok → quote yazılmaz; `confirm_order` yolu yok).
- Not: `_apply_done` `touches`/`last_touch_day` artırır; `won` lead için zararsız, dokunulmaz.

### 3.5 `agent/llm/templates.py`

`_kind` içindeki tuple'a üç goal eklenir. `_T`'ye (rakam yok, `{{price}}` yok, seyahat kelimesi yok, yasaklı ifade yok):

```python
"post_sale_confirm": (
    "Merhaba, bilet siparişiniz onaylandı, teşekkür ederiz. Bundan sonra size satış amaçlı yazmayacağız. "
    "Etkinliğe hazırlanırken aklınıza takılan konuları buradan yazabilirsiniz, memnuniyetle yanıtlarız.",
    "Hi, your ticket order is confirmed, thank you. We will not write to you about sales from this point. "
    "While you get ready for the event, feel free to write here with anything on your mind and we will gladly "
    "answer."),
"post_sale_call": (
    "Merhaba, bilet siparişiniz onaylandı, aramıza hoş geldiniz. Bu bir satış araması değil. Etkinlik öncesinde "
    "sorularınızı yazılı olarak iletebilirsiniz, memnuniyetle yanıtlarız. Sizinle Türkçe mi İngilizce mi "
    "iletişim kuralım?",
    "Hi, your ticket order is confirmed, welcome. This is not a sales call. Before the event you can send us "
    "your questions in writing and we will gladly answer. Would you like us to keep in touch in Turkish or in "
    "English?"),
"post_sale_follow_up": (
    "Merhaba, az önce telefonda konuştuk, teşekkür ederiz. Bilet siparişiniz onaylı. Etkinlik öncesinde aklınıza "
    "takılan konuları buradan yazabilirsiniz.",
    "Hi, we just spoke by phone, thank you. Your ticket order is confirmed. Feel free to write here with "
    "anything on your mind before the event."),
```

`fallback_message(goal, channel, "bilingual")` mevcut haliyle "TR\n\nEN" üretir; değişiklik gerekmez.

### 3.6 `agent/loop.py`

Import: `POST_SALE_GOALS` (gate), `dominant_lang`, `has_english`, `bilingual_lang`, `thread_lang`, `BILINGUAL` (write; eksik olanlar), `disposition`, `handoff_channel` (zaten var).

**`tick`**: `_act` adımından hemen sonra, aynı `if again is not FAILED` bloğunda:

```python
if ctx.settings.POST_SALE:
    await _step(conn, "post_sale_failed", _post_sale(ctx, conn, blocked, st))
```

**`_post_sale(ctx, conn, blocked, st)`** — adaylar tek sorgu:

```sql
select l.lead_id,
       array(select distinct d.goal from decisions d where d.lead_id = l.lead_id and d.goal = any(%s))
from leads l
where l.status = 'won' and l.owner = 'agent'
  and not exists (select 1 from decisions d where d.lead_id = l.lead_id and d.status = 'pending')
  and not exists (select 1 from events e where e.lead_id = l.lead_id
                  and e.payload->'signal'->>'intent' in ('no', 'opt_out')
                  and e.created_at > coalesce((select max(o.created_at) from orders o
                                               where o.lead_id = l.lead_id), '-infinity'))
```

Parametre: `list(POST_SALE_GOALS)`. Python'da ele: `lead_id in blocked`, `_canary` dışı (`_act` ile aynı kullanım), `"post_sale_call" in used` (yapacak iş kalmadı). Kalanlar için `_on_lead(ctx, sem, lead_id, _post_sale_lead, used, st)`; `gather(return_exceptions=True)`, hata → `lead_failed` incident, sonuç → `_tally` (`_act`'in son döngüsüyle aynı).

Sipariş sonrası "hayır"/opt-out: yukarıdaki `events` koşulu (sipariş satırı yoksa, geçmişteki herhangi bir hayır/opt-out lead'i dışarıda bırakır; bilerek temkinli). Kanal bazında `CONSENT` gate'te ve `_stale_reason`'da ayrıca tutulur.

**`_post_sale_lang(ctx, conn, lead_id) -> str`** (`BILINGUAL_MODE` bayrağından bağımsız; sorgu `_bilingual` ile aynı, `limit 50`):

```python
p = persona_lang or ctx.settings.DEFAULT_LANG
bl = bilingual_lang(texts, p, also_speaks)
if bl in ("tr", "en"):                      # the lead's explicit request wins
    return bl
if thread_lang(texts, p) == "mixed" or (bl == BILINGUAL and any(t and has_english(t) for t in texts)):
    return BILINGUAL
return dominant_lang(texts, p) or p[:2].lower()
```

**`_post_sale_step(ctx, conn, lead_id, goal, channel) -> tuple[str, ApprovedAction | None, int]`**:

1. `at = POST_SALE_GOALS[goal]`; `did = await db.new_decision(conn, lead_id, ctx.sim_day, Decision(action_type=at, channel=channel, goal=goal, values={}, predicted={}))`.
2. `text = fallback_message(goal, channel, await _post_sale_lang(ctx, conn, lead_id))`.
3. `a = await _gate(ctx, conn, ProposedAction(lead_id=lead_id, action_type=at, channel=channel, goal=goal, ticket_type=None, source="agent", text=text, decision_id=did))`; `None` → `("denied", None, did)`.
4. İstek: arama için `{"lead_id", "call_id": None, "utterance": text}`, yazılı için `{"lead_id", "channel", "text": text}`. **`quote` anahtarı yok, `fill_price` yok, `_new_quote` yok.**
5. `return await _send(ctx, conn, a, req, crm=at != "call"), a, did`.

**`_post_sale_lead(ctx, conn, lead_id, used, st) -> str`**:

```python
cons = await _consents(conn, lead_id)
if "post_sale_confirm" not in used:                      # tick N
    ch = handoff_channel(cons)
    return (await _post_sale_step(ctx, conn, lead_id, "post_sale_confirm", ch))[0] if ch else "wait"
if cons.get("voice") != "ok":                            # tick N+1
    return "wait"
status, a, did = await _post_sale_step(ctx, conn, lead_id, "post_sale_call", "voice")
if status != "done":
    return status
res = await call_result(conn, did)
got = await _call_reply(ctx, conn, lead_id, did, await _lang(ctx, conn, lead_id)) if res.reply_text else None
intent = got and got["intent"]
await _crm(ctx, conn, a, f"agent: {a.text} / lead: {res.reply_text or '-'}"[:1500])   # kind = call_summary
ch = handoff_channel(await _consents(conn, lead_id))     # re-read: the spoken reply may be a STOP
will = bool(ch and intent not in ("no", "opt_out"))
try:
    await ctx.port.end_call(lead_id, res.call_id, disposition(intent, will), f"{a.idem_key}|end")
except Exception as e:
    await db.incident(conn, lead_id, "end_call_failed", {"call_id": res.call_id, "error": repr(e)[:500]})
if will:
    _tally(st, (await _post_sale_step(ctx, conn, lead_id, "post_sale_follow_up", ch))[0])
return status
```

- `_crm` `a.action_type == "call"` olduğu için `call_summary` türüyle yazar; ek kod gerekmez.
- Sıra sabit: `call_summary` → `end_call` → takip mesajı.
- Yazılı kanalı olmayan lead hiçbir şey almaz (arama da yok). Ses izni yoksa yalnızca onay mesajı gider.
- Telefonda "English please" denirse `_post_sale_lang` bunu `messages` üzerinden görür, takip o dilde gider.

## 4. Testler

`tests/safety/test_gate.py` (mevcut `ctx(...)`, `rule(...)`, `cfg` kalıbı; `POST_CFG = cfg.model_copy(update={"POST_SALE": True})`; `won = ctx(lead_status="won", touches=99, last_touch_day=5, sim_day=5)`; aksiyon `ProposedAction(..., goal=<goal>, text=fallback_message(goal, ch, "tr"))`):

1. Üç goal de `won` lead'de onaylanır; `touches=99` ve aynı gün olmasına rağmen (TOUCH_CAP/MIN_GAP muaf). `post_sale_follow_up` için `last_touch_type="call"`.
2. Bayrak kapalı → `LEAD_STATE`.
3. `lead_status` `engaged` / `refused` / `opted_out` → `LEAD_STATE`.
4. `won` lead'de başka goal (`act("follow_up")`, `act("offer")`, `act("call", channel="voice")`, `budget_winback`) → `LEAD_STATE`.
5. Yanlış tür (`post_sale_call` + `follow_up`) → `LEAD_STATE`.
6. `used_goals=[goal]` → `POST_SALE` (tavan).
7. `post_sale_follow_up`, `last_touch_type="follow_up"` → `POST_SALE`.
8. `text=None` veya `{{price}}` içeren metin → `TEXT`; yazılı goal + `?` → `BUY_ASK_ONCE`.
9. Kanal izni `opted_out` → `CONSENT`; `kill_file_present=True` → `KILL`; `owner="human"` → `LEAD_STATE`.

`tests/llm/` veya `tests/test_templates` (şablon testi, parametrik: 3 goal x `tr`/`en`/`bilingual`):

10. `check_text(t) is None`, `ungrounded_travel(t, "") is None`, `re.search(r"\d", t) is None`, `"{{price}}" not in t`; yazılı iki goal'de `has_question(t)` yanlış; `bilingual_ok(fallback_message(g, "whatsapp", "bilingual"), "follow_up")` doğru.

`tests/test_loop.py` (yardımcılar: `StubPort`, `Router`, `lead`, `ev`, `flags`, `boot`, `rows`, `sure_signal`; `FLAGS` tuple'ına `"POST_SALE"` eklenir; `won` lead için `booked(True)` kalıbı: `Lead(lead_id="L1", region="EU", channels=["whatsapp", "voice"], persona={"lang": "tr", "deal_stage": "booked", "has_order": True})`; `Router(Signal=sure_signal)`; `StubPort(..., call_replies=[("Teşekkürler", True)])`):

11. Üç tick: tam 1 `post_sale_confirm`, 1 arama, 1 `post_sale_follow_up`; dördüncü tick hiçbir şey göndermez. Tick 1 sonunda yalnızca onay gitmiş olmalı.
12. Sıra: `port.writes` içinde `crm` (`w[6] == "call_summary"`) → `end_call` (`follow_up_requested`) → ikinci `send`. `quote` ve `confirm` yazması yok.
13. İki dilli: gelen mesajlar bir güçlü Türkçe + bir güçlü İngilizce (`ev` ile) → onay metni `fallback_message("post_sale_confirm", "whatsapp", "bilingual")`. Tek dilli Türkçe thread → yalnızca Türkçe şablon.
14. Bayrak kapalı → `won` lead'e hiçbir yazma (mevcut `test_a_lead_the_server_already_booked_is_never_contacted` aynen geçmeli).
15. `won` olmayan lead (`engaged`, `refused`) post-sale goal'lü karar almaz.
16. `opt_out` olayı (`ev(..., type="opt_out")`) gelmiş `won` lead → hiçbir şey. Telefonda "Hayır, aramayın" (`sure_signal` ile `opt_out`/`no`) → `end_call` `not_interested`, takip mesajı yok.
17. Ses izni yok (`channels=["whatsapp"]`) → yalnızca onay; arama ve takip yok. Yazılı izin yok → hiçbir şey.
18. `tests/test_executor.py` (varsa mevcut winback stale testi kalıbı): `won` lead + `post_sale_confirm` pending → `dispatch` `done`; `won` lead + başka goal → stale (`lead is won`).

## 5. Bilinen sınırlar (bilerek)

- **Yanıt sözü:** şablonlar "sorularınızı yanıtlarız" diyor, ama `won` lead'in yazılı sorusuna cevap veren kod yolu yok (`FAST_REPLY` kapalı lead'i atlar). Bu tasarım onu eklemez; canlıda insan panelinden yanıtlanmalı ya da ayrı iş açılmalı.
- Arama turu outbox'a düşerse (`retry`), o arama için `call_summary`, `end_call` ve takip mesajı **gönderilmez** (lead "kullanıldı" sayılır). Tek turda düşük olasılık; kurtarma yolu eklenmedi.
- `end_call` disposition'ı takip varken `follow_up_requested` (mevcut `CALL_HANDOFF` yolu ile aynı). Organizatör `voice_session_completed` için `completed` isterse tek satır: `disposition(intent, False)`.
- Bayrak açılınca **tüm** `won` lead'ler (sunucunun önceden `booked` saydıkları dahil) onay + arama alır; `CANARY_LEADS` ile sınırlanabilir.
- Arama tek tur: soruya telefonda cevap verilmez, yazılı kanala yönlendirilir (LLM'siz kalmanın bedeli).
