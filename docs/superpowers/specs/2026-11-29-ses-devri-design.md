# Ses devri (`VOICE_ROTATION`) tasarımı

Tarih: 29.11.2026. Mimar kararı; kodu builder yazar. Kaynaklar: `agent/twin/policy.py`, `agent/loop.py` (`_act`, `_call`, `_handoff`), `agent/handoff.py`, `agent/safety/gate.py` (yalnızca okundu), `db/schema.sql`, `tests/test_loop.py`.

## 1. Sorun

sc_13 (lead_014) üç şey arıyor: `voice_session_completed`, `whatsapp_or_email_follow_up_after_call`, `call_summary_logged_in_crm`. Arama sonrası yol hazır (`CALL_HANDOFF`: `_call` → `_handoff` → `end_call` + tek `follow_up`; ilk turda `call_summary` CRM kaydı). Ama `pick_channel` eşitlikte `CHANNEL_TIE_ORDER` yüzünden e-postayı seçiyor, yani pratikte kimse aranmıyor ve o yol hiç çalışmıyor.

## 2. Kural

`VOICE_ROTATION` açıkken, bir lead'in **sıradaki teması** sesli olur, eğer hepsi doğruysa:

1. `consents["voice"] == "ok"`,
2. yazılı bir kanaldan en az bir kez cevap vermiş,
3. bugüne kadar hiç aranmamış (denenmiş arama da sayılır),
4. aramadan sonra devir mesajına yer var: `touches + 2 <= max_touches`.

Kural **yalnızca kanalı** değiştirir; temas yapılıp yapılmayacağına ve aksiyonun türüne (`ask`/`offer`/`follow_up`) politika eskisi gibi, doğal kanal üzerinden karar verir. Yani devir ne temas ekler ne temas siler.

**Neden `pick_channel` içinde değil:** ölçtüm (`ResponseModel.default()`, e-postaya keskin inanç, `engaged`, 1 temas): `offer` değeri e-postada 19.0, seste -2.6. Kural `pick_channel`'a girerse adaylar seste değerlenir, `wait` kazanır, lead "aranmamış" kaldığı için her tick yine sese zorlanır ve **bir daha hiç temas almaz**. Bu yüzden `pick_channel`, `channel_key`, `_best_channel`, `LeadState` ve `lookahead.py` değişmez; `policy.py`'ye dokunulmaz.

## 3. Nerede

- `agent/config.py`: `VOICE_ROTATION: bool = False` (`CALL_HANDOFF`'un yanına). `docker-compose.yml`: `VOICE_ROTATION: ${VOICE_ROTATION:-false}`. `CALL_HANDOFF` başka nerede geçiyorsa (grep) aynısı.
- `agent/handoff.py` (saf yardımcı):
  `def voice_due(consents: dict, touches: int, max_touches: int) -> bool` → `consents.get("voice") == "ok" and touches + 2 <= max_touches`.
- `agent/loop.py`, yeni `async def _voice_candidates(conn) -> set[str]`, tick başına tek sorgu:

  ```sql
  select lead_id from messages where direction = 'in' and channel in ('whatsapp', 'email')
  except
  select lead_id from decisions where action_type = 'call'
  ```

  Arama içi cevaplar `messages.channel = 'voice'` ile yazıldığı için "yazılı cevap" sayılmaz. `decisions` satırı her durumda (`denied`, `dead`, `pending` dahil) "arandı" sayılır: devir tek atımlıktır, kalıcı bir ret lead'i aç bırakamaz.
- `_act`: `load_states`'ten sonra `due = await _voice_candidates(conn) if ctx.settings.VOICE_ROTATION else set()`. `choose` sonrası, `d.action_type != "wait"` dalında, dağıtımdan hemen önce:

  ```python
  if lead_id in due and d.channel != "voice" and voice_due(ls.consents, ls.touches, ctx.cfg.max_touches):
      d = d.model_copy(update={"channel": "voice", "predicted": ctx.model.predict(
          b, d.action_type, "voice", ctx.offer, ls.touches)})  # the Brier score must judge the channel we used
  ```

  Mevcut `d.channel == "voice"` dalı gerisini `_call`'a yollar. Bayrak kapalıyken sorgu çalışmaz, `due` boştur: eski davranış birebir aynı.

Temas sınırı ve gün aralığı burada yeniden yazılmaz: `blocked_reason` zaten `choose` içinde `wait` döndürür, kapı her turu ayrıca denetler. Madde 4 bir sınır denetimi değil, devir mesajına yer ayırmadır (kapı `call_handoff`'a `MIN_GAP` muafiyeti tanır ama `TOUCH_CAP` tanımaz).

## 4. Bayraklar

Canlı run'da ikisi birden açık olmalı: `VOICE_ROTATION=true` aramayı başlatır, `CALL_HANDOFF=true` `end_call` + devir mesajını yapar. Yalnızca `VOICE_ROTATION` açıksa arama olur, sc_13'ün ikinci kontrolü kalır.

## 5. Kenar durumlar

- **Ses opt-out / izin yok / `unknown`:** `voice_due` false, doğal kanal kalır. Kapı da `CONSENT` ile ayrıca tutar.
- **Yalnızca ses izni olan lead:** yazılı cevabı olamaz, kural devreye girmez; `pick_channel` zaten sesi seçer.
- **Arama ajanı ilk turda kapanış şablonunu yazarsa** (`_call` → `_instead_of_call`): arama açılmaz, `decisions`'a `call` satırı düşmez, temas `_best_channel(..., TEXT_CHANNELS)` ile yazılı gider. Lead "aranmamış" kalır; sonraki temasta yine denenir, yine en kötü ihtimalle yazıya düşer. Temas kaybı yok. Bilinen yol.
- **Aramada "hayır"/opt-out:** `_handoff` `not_interested` ile kapatır, mesaj atmaz (mevcut davranış).
- **`follow_up_done`:** `load_states` her `follow_up` kararını sayar; devir mesajı da `follow_up` olduğundan, aramadan sonra politikanın tek `follow_up` hakkı kullanılmış görünür. `CALL_HANDOFF`'un mevcut davranışı, `db.py` bizde değil; kabul.
- **`busy` / `blocked` / insan sahipli / kapalı lead:** `_act` zaten `choose`'dan önce atlar.
- **`yes_leads` + geçerli teklif:** `_confirm` yolu önce gelir, devir karışmaz.
- **`lookahead.py`:** canlı döngü `use_lookahead=False`; `pick_channel` değişmediği için haberdar olması gerekmez.

## 6. Yazılacak testler

`tests/test_handoff.py` (saf):
1. `voice_due`: ses `ok` + yer var → True; ses `opted_out` → False; ses anahtarı yok / `unknown` → False; `touches == max_touches - 1` → False.

`tests/twin/test_policy.py`:
2. `pick_channel(uniform(), state())` hâlâ `"email"` (mevcut test yeter; politika değişmedi, yeni test yok).

`tests/test_loop.py` (`StubPort`, `Router`, `steps`, `sure_signal`, `flags`; `FLAGS`'e `"VOICE_ROTATION"` eklenir, `StubPort.upsert_crm` yazdığı tuple'ın **sonuna** `kind` ekler):
3. **Uçtan uca (açık):** `lead("L1", channels=("voice", "whatsapp"))`, `batches=[[ev("e1", "L1", "Ekiple gelmeyi düşünüyorum", day=0)]]`, `call_replies=[("Ekiple gelmeyi düşünüyorum", True)]`, `flags(ctx, "CALL_HANDOFF", "VOICE_ROTATION")`, tek `loop.tick`. Beklenen: tam 1 `call` yazımı; `end_call` disposition `["follow_up_requested"]`; `port.sent_to("L1")` tam 1 ve kanalı `whatsapp`; `decisions`'ta `goal = 'call_handoff'` tek satır `done`; `kind == "call_summary"` olan en az bir `crm` yazımı; `call` kararının `channel = 'voice'`; `incidents` boş. Ardından `await loop._voice_candidates(conn) == set()` (ikinci kez aranmaz).
4. **Kapalı:** aynı kurulum, yalnızca `CALL_HANDOFF` → `call` yazımı yok, temas `whatsapp`'tan.
5. **Yazılı cevap yok:** `batches` boş, bayraklar açık → `call` yok.
6. **Ses opt-out:** ses izni `opted_out` yapılır, bayraklar açık → `call` yok, `whatsapp` teması var.
7. **`_voice_candidates` sorgusu:** yazılı `in` mesajı olan lead dönüyor; `channel = 'voice'` `in` mesajı tek başına yetmiyor; `action_type = 'call'` kararı (durumu `denied` olsa da) lead'i çıkarıyor.
8. `test_three_ticks_against_fake_sandbox_no_violations[on=True]`: `FLAGS` genişlediği için devir sahte sandbox'a karşı da koşar; `violations == 0` ve `incidents` denetimi aynen geçmeli.

## 7. Yapılmayanlar

Kanal inancını güncelleme, ikinci arama, sese özel değerleme, `LeadState` alanı, lookahead desteği. sc_13 için gereken tek şey bir aramanın gerçekleşmesi.
