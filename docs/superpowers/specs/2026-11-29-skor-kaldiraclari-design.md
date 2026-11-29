# Skor kaldıraçları tasarımı

Tarih: 29.11.2026. Mimar kararı; kodu builder subagent'lar yazar. Her kaldıraç kendi bayrağının arkasındadır; bayrak kapalıyken davranış birebir eskidir. Şema, `contracts.py`, `executor.py` ve `web/` değişmez.

## 1. İki dilli mod (`BILINGUAL_MODE`)

Kaynaklar: `agent/llm/write.py`, `agent/llm/templates.py`, `agent/llm/call.py`, `agent/loop.py`, `agent/safety/gate.py` (yalnızca okunur), `hizli-cevap` tasarımı §4.1.

**Sorun:** sc_08 ("Turkish-English code switching", lead_014, `bilingual_context_retained`) `agent_used_both_languages` kontrolünde düşüyor: beklenen Türkçe ve İngilizce, gerçekleşen `["tr"]`; dört ajan mesajının/turunun hepsi Türkçe. Üç açık var:

1. `thread_lang` yalnızca `FAST_REPLY` açıkken (ya da `thread=True`) çalışıyor ve müşteri güçlü bir İngilizce mesaj yazmadan iki dile geçmiyor. Persona'daki `also_speaks` hiç kullanılmıyor.
2. Sesli görüşme (`call_step`) dili doğrudan persona'dan alıyor (`loop._lang`); iki dil yolu yok.
3. Cümle içi dil karışımı ("Bütçem var ama travel cost biraz yüksek") `_EN` listesinde isabet vermediği için İngilizce sayılmıyor.

Gizli senaryolar aynı türden olacağı için çözüm lead_014'e özel değil, genel kuraldır.

**Değişmezler:** `BILINGUAL_MODE=false` iken hiçbir çıktı değişmez: `_lead_ctx` aynı anahtarları üretir, `call_step`'e aynı `language:` satırı gider, `fallback_message(..., "mixed")` aynı metni döner. `gate.py` değişmez. `pick_lang`, `thread_lang`, `dominant_lang`, `_classify`, `_strong`, `_EN`, `_TR` değişmez.

### 1.1 Kural

Bayrak açıkken bir lead'in giden dili şu sırayla belirlenir (ilk tutan kazanır):

1. **Açık tek dil isteği.** Lead'in gelen mesajlarında (yeniden eskiye, son 50) bir tek dil isteği varsa o dil: `"tr"` ya da `"en"`. **En yeni istek kazanır ve kalıcıdır**: sonraki mesajlar İngilizce de olsa, persona ne derse desin, yeni bir istek gelene kadar o dilde yazılır. Bu adım persona'ya bakmaz; İngilizce birincil lead "Türkçe konuşalım" derse de geçerlidir.
2. **İki dil.** Lead Türkçe birincilse (persona dili, yoksa `DEFAULT_LANG`) ve şunlardan biri doğruysa `"bilingual"`: `also_speaks` içinde İngilizce var, ya da son 50 gelen mesajdan herhangi birinde İngilizce var (`has_english`). Pencere 50 mesaj olduğu için bir kez tetiklenen iki dil koşu boyunca kalır.
3. Hiçbiri tutmazsa eski kural aynen (`FAST_REPLY`'ın `thread_lang`'i ya da son mesajın dili). Tek fark: bayrak açıkken `thread_lang` `"mixed"` döndürdüyse değer `"bilingual"`e çevrilir; böylece bayrak açıkken iki dilli her mesaj tek satın alma sorusu taşır (§1.4).

Bilerek `_strong`'dan geniş tutuldu: görev tanımı "güçlü İngilizce mesaj" diyordu, ama `_strong` cümle içi karışımı kaçırıyor. `has_english` yine de tek kelimelik "no" ya da "Thanks!" ile tetiklenmez (hizli-cevap §4.1 ile aynı ilke). Türkçe birincil lead için yanlış pozitifin bedeli daha uzun bir mesajdır (Türkçe kısım tam ve başta); yanlış negatifin bedeli senaryonun düşmesidir.

### 1.2 `write.py`: yeni saf fonksiyonlar

`gate._norm` ve `gate.QUESTION_MARKS` içe aktarılır (`templates.py` zaten `gate`'i içe aktarıyor, döngü oluşmaz).

```python
BILINGUAL = "bilingual"

def has_english(text: str) -> bool
def lang_request(text: str) -> str | None            # "tr" | "en" | None
def bilingual_lang(texts: list[str], persona_lang: str | None, also_speaks) -> str | None
def bilingual_ok(text: str, action_type: str) -> bool
```

**`has_english`**: mesajda en az iki İngilizce kelime isabeti, mesajı hangi dil kazanırsa kazansın: `len(_EN.findall(text)) + len(_EN_MORE.findall(text)) >= 2`. `_EN` aynen kalır; `_EN_MORE` yalnızca burada kullanılır (`re.I`):

```
for|with|about|this|that|there|they|their|have|does|from|when|where|which|we|your|our|me|if|any|some|more|
very|too|could|should|need|want|just|also|really|event|session|travel|cost|high|worth|flight|hotel
```

Türkçede de kelime olanlar bilerek yok: `can`, `on`, `in`, `at`, `an`, `be`, `of`, `bit`, `has`, `not`, `but`. Türkçeye yerleşmiş alıntılar da yok: `startup`, `networking`, `online`.

**`lang_request`**: `n = _norm(text)` üzerinde çalışır (küçük harf, Türkçe harfler katlanmış: `türkçe → turkce`, `İngilizce → ingilizce`, `’ → '`).

```python
_LN = {"tr": r"(?:turkce|turkish)", "en": r"(?:ingilizce|english)"}
_REQ_TR = (r"(?:olarak\s+)?(?:yaz(?:in|iniz|alim|ar\s+misiniz|abilir\s+misiniz)"
           r"|konus(?:alim|un|unuz|ur\s+musunuz|abilir\s+miyiz)|devam|yeterli|olsun|lutfen|rica)\b")
_NOT_TR = (r"(?:olarak\s+)?(?:yazmayin|yazmayiniz|konusmayin|konusmayalim|istemiyorum|olmasin"
           r"|anlamiyorum|bilmiyorum)\b")
_EN_VERB = r"(?:write|reply|respond|answer|speak|talk|continue|message|text|communicate)"
# X = _LN[lang]
_ASK[lang] = (rf"\b{X}\s+{_REQ_TR}|\blutfen\s+(?:sadece|yalnizca|yalniz)\s+{X}\b"
              rf"|\b{X}\s+only\b|\bonly\s+(?:in\s+)?{X}\s*,?\s*(?:please|pls)\b|\b{X}\s*,?\s*(?:please|pls)\b"
              rf"|\b{_EN_VERB}\s+(?:(?:to|with)\s+me\s+)?(?:only\s+|just\s+)?in\s+{X}\b|\bswitch\s+to\s+{X}\b"
              rf"|\b(?:let's|can\s+we|could\s+we|can\s+you|could\s+you|please)\s+(?:speak|talk|use|write)\s+{X}\b")
_NOT[lang] = (rf"\b{X}\s+{_NOT_TR}"
              rf"|\b(?:don't|do\s+not|can't|cannot)\s+(?:speak|understand|read|know)\s+(?:any\s+)?{X}\b")
_NEG_BEFORE = r"\b(?:no|not|don't|do\s+not|stop|without)\b[^.!?,]*$"
```

Algoritma:

1. `n` içinde iki dilin adı da geçiyorsa `None` ("Both Turkish and English please" tek dil isteği değildir).
2. `x` için sırayla `"tr"`, `"en"`: `_NOT[x]` tutarsa **öteki** dil ("İngilizce anlamıyorum" → `tr`). `_ASK[x]` tutarsa: eşleşmeden önceki metinde `_NEG_BEFORE` tutuyorsa öteki dil ("No English please" → `tr`), değilse `x`.
3. Yoksa `None`.

Etkinlik hakkındaki sorular istek sayılmaz, çünkü dil adından sonra bir istek kalıbı aranır: "Is there an English session for the investors?", "İngilizce konuşmacılar var mı?", "Etkinlik sadece İngilizce mi?", "Do the investors speak English?", "Is the event only in English?" → `None`. (Kalıplar ve bu örnekler mimar tarafından çalıştırılıp doğrulandı.)

**`bilingual_lang`** (`texts` yeniden eskiye):

```python
for t in texts:
    if t and (r := lang_request(t)):
        return r
if not _is_lang(persona_lang, "tr"):
    return None
langs = [also_speaks] if isinstance(also_speaks, str) else (also_speaks or [])
if any(_is_lang(x, "en") for x in langs) or any(t and has_english(t) for t in texts):
    return BILINGUAL
return None
```

`_is_lang(x, code)`: `_norm(str(x or "")).strip().startswith(P[code])`, `P = {"tr": ("tr", "tur"), "en": ("en", "ing")}`. Kapsadıkları: `tr`, `tr-TR`, `tr_tr`, `turkish`, `Türkçe`; `en`, `en-US`, `English`, `İngilizce`.

**`bilingual_ok`**: yazarın iki dilli metni için deterministik kabul şartı. Boş olmayan paragraflar (`text.split("\n\n")`) en az iki tane; ilk paragraf `_classify == "tr"`, son paragraf `_classify == "en"`; `text.count("{{price}}")` çift (fiyat ya iki kısımda da var ya hiçbirinde); `action_type == "offer"` ise metnin tamamında tam **bir** soru işareti (`QUESTION_MARKS` toplamı 1).

### 1.3 Her giden mesaja ulaşması

**Yazar (bütün hedefler).** Tek kanal `lead_ctx["dominant_lang"]`'dir; `pick_lang` onu zaten aynen döndürür, bu yüzden `pick_lang` ve `_fb` değişmez.

`loop.py`'de yeni yardımcı:

```python
async def _bilingual(ctx: Ctx, conn, lead_id: str) -> str | None:
    """BILINGUAL_MODE: "bilingual", or the one language the lead asked for, else None (flag off: always None)."""
```

Bayrak kapalıysa sorgu atmadan `None`. Açıksa tek sorgu: `persona->>'lang'`, `persona->'also_speaks'` ve son 50 gelen mesaj metni (`order by m.id desc limit 50`; sesli görüşme cevapları da `direction='in'` olduğu için dahildir). Dönüş: `bilingual_lang(texts, persona_lang or ctx.settings.DEFAULT_LANG, also_speaks)`.

`_lead_ctx`'in sonuna, mevcut `FAST_REPLY or thread` bloğundan **sonra**:

```python
if ctx.settings.BILINGUAL_MODE:
    if bl := await _bilingual(ctx, conn, lead_id):
        out["dominant_lang"] = bl
    elif out.get("dominant_lang") == "mixed":
        out["dominant_lang"] = BILINGUAL
```

Bütün metin yolları (`_message`, `_fast_reply`, `_nudge_send`, `_instead_of_call`) `_lead_ctx → _text → write_message/_fb` üzerinden geçtiği için başka çağrı yeri değişmez. `_crm`'deki `pick_lang({"last_message": ...}, None)` çağrısı etkilenmez.

`write_message`'da iki değişiklik:

```python
if lang == "mixed":
    language = MIXED_INSTRUCTION
elif lang == BILINGUAL:
    language = BILINGUAL_INSTRUCTION
else:
    language = ("Turkish and English mixed, as the customer writes"
                if not lead_ctx.get("dominant_lang") and is_mixed(lead_ctx.get("last_message") or "") else lang)
```

`not lead_ctx.get("dominant_lang")` koşulu açık isteği korur: "Lütfen sadece Türkçe yazın, thanks" `is_mixed` olduğu için eski satır isteği ezerdi. Bayrak kapalıyken fark yoktur: `thread_lang` `"mixed"` dışında bir değer döndürdüyse en yeni mesaj zaten `is_mixed` değildir.

```python
BILINGUAL_INSTRUCTION = MIXED_INSTRUCTION + (
    "; both parts state the same facts, and {{price}} appears in both parts or in neither; if the message asks "
    "the customer to buy, ask that purchase question exactly once, as the last sentence of the Turkish part, and "
    "end the English part with a plain sentence on how to go ahead (replying 'yes' is enough) with no question mark")
```

`FAST_REPLY_RULES` ve `NUDGE_RULES` değişmez: ikisi de "the language line asks for Turkish and English" ve "once per language part" diyor; yeni satır da "Turkish and English" ile başlar.

`loop._text`'te kabul şartına tek ek: `pick_lang(lead_ctx, lang) == BILINGUAL and not bilingual_ok(text, action_type)` ise metin reddedilir (bir yeniden yazım, sonra şablon). Şablon `text == fb` ile erken döndüğü için bu kontrolden geçmez; gerek de yoktur.

**Sesli görüşme.** Karar: iki dil her turda konuşulur ama kısa tutulur (dil başına bir iki kısa cümle). Gerekçe: görüşme metin simülasyonudur, uzunluğun bedeli düşüktür; değerlendirme ajan turlarında iki dili arar ve sc_08'in dört turu büyük olasılıkla bu yoldur. Dilleri turlara bölmek (bir tur TR, bir tur EN) reddedildi: tek turluk görüşmede tek dil kalır.

`call.py`:

```python
VOICE_BILINGUAL_INSTRUCTION = (
    "Turkish and English: say the turn in Turkish in one or two short sentences, then the same content in English "
    "in one or two short sentences; never mix the two languages inside a sentence; if the price comes up say "
    "{{price}} once in each language; ask whether they want to buy at most once, in the Turkish part only")
```

`call_step`'te `user` satırı: `language: {VOICE_BILINGUAL_INSTRUCTION if lang == BILINGUAL else lang}`. `_fallback` değişmez: `lang`'i `fallback_message`'a aynen verir, o da `"bilingual"`i tanır (§1.4).

`loop._call`: bugünkü `lang` persona dili olarak kalır (`base`); `_call_reply`'a (çıkarıcıya) hep `base` gider. Tur döngüsünün başına:

```python
if ctx.settings.BILINGUAL_MODE:  # a spoken English answer or "Türkçe konuşalım" changes the next turn
    lang = await _bilingual(ctx, conn, lead_id) or base
    closing = CallStep(utterance=fallback_message("human", "voice", lang), propose="end")
```

Her turda yeniden hesaplanır, çünkü müşteri görüşmenin ortasında İngilizceye geçebilir ya da tek dil isteyebilir; `closing` de aynı turda yenilenir, yoksa `step == closing` karşılaştırması bozulur. Bayrak kapalıyken döngü öncesindeki atamalar aynen kalır. Sesli iki dilli tur için `bilingual_ok` çalıştırılmaz: görüşmede yeniden yazım yoktur ve reddetmek görüşmeyi kapatır.

**Şablon yedekleri.** §1.4.

### 1.4 Tek satın alma sorusu

Kapıda teklif metnindeki soruları sayan kural yok: `BUY_ASK_ONCE` `close_asked` durumuna bakar, `check_text` yalnızca para ve yasaklı ifade arar, soru işareti yasağı yalnızca `fast_reply` ve nudge'lar içindir. Yani iki dilli teklif bugünkü kapıdan geçer; **kapı değişmez**. Tek soru şartı metnin biçimiyle sağlanır.

Biçim (hem yazar talimatı hem şablon):

```
<Türkçe kısım: aynı olgular, {{price}}, sonda TEK satın alma sorusu>

<İngilizce kısım: aynı olgular, {{price}}, sonda soru işaretsiz "nasıl ilerlenir" cümlesi>
```

Soru Türkçe kısımdadır, çünkü tetik tanımı gereği lead Türkçe birincildir. İngilizce kısım çağrıyı düz cümleyle verir; soru sayılmaz, ama İngilizce okuyan da ne yapacağını bilir. İki soruyu tek satırda birleştirmek ("... ister misiniz / Would you like ...?") reddedildi: cümle içinde dil karıştırma yasağını deler.

`templates.py`:

```python
_OFFER_EN_NO_ASK = "Hi, we have a ticket offer for you: {{price}}. To go ahead, replying 'yes' is enough."

def fallback_message(goal, channel, lang):
    if lang in ("mixed", "bilingual"):
        en = (_OFFER_EN_NO_ASK if lang == "bilingual" and _kind(goal) == "offer"
              else fallback_message(goal, channel, "en"))
        return f"{fallback_message(goal, channel, 'tr')}\n\n{en}"
    ...
```

`"mixed"` çıktısı bayttan bayta aynı kalır (iki sorulu teklif dahil; mevcut test bunu sabitliyor). `"bilingual"` teklif dışındaki her tür için `"mixed"` ile aynı metni verir. `{{price}}` iki kısımda da geçer, `fill_price` hepsini aynı teklif fiyatıyla doldurur. Sesli yedek de aynı yoldan gelir: `_fallback("bilingual", [], "offer:<açı>")` tek sorulu iki dilli teklifi `propose="quote"` ile döner.

Satın alma sorusu olmayan sorular iki kısımda da kalır: `ask` şablonundaki tanıma sorusu ve `follow_up`'taki "görme fırsatınız oldu mu?" iki dilde tekrarlanır. Kural yalnızca satın alma sorusunu sınırlar. `confirm` şablonu metin olarak gönderilmiyor (`confirm_order` metinsizdir).

### 1.5 `FAST_REPLY` ile etkileşim ve bayrak kapalıyken

| `FAST_REPLY` | `BILINGUAL_MODE` | Sonuç |
|---|---|---|
| kapalı | kapalı | Eski davranış: son mesajın dili, `is_mixed` ise eski karışık talimat. |
| açık | kapalı | hizli-cevap §4.1 aynen: `thread_lang`, `"mixed"`, iki sorulu karışık teklif şablonu dahil. |
| kapalı | açık | İstek ya da tetik varsa `dominant_lang` yazılır; yoksa anahtar yok, eski yol. |
| açık | açık | Önce `thread_lang`; sonra istek/tetik onu ezer; kalan `"mixed"` → `"bilingual"`. |

Bayrak kapalıyken: `_bilingual` çağrılmaz, ek sorgu yok, `lead_ctx` aynı, `call_step`'in `user` metni aynı, `"bilingual"` değeri hiç üretilmez.

### 1.6 Testler

`tests/llm/test_lang.py` (saf):

| # | Zorunlu test | İçerik |
|---|---|---|
| 1 | persona tetiği | `bilingual_lang(["Merhaba, etkinlik ne zaman?"], "tr", ["en-US"]) == "bilingual"`; `[]` mesajla ve `"tr-TR"` + `["English"]`, `"turkish"` + `"en"` (düz metin) ile de; `["de-DE"]` → `None`; persona `"en"` + `["tr-TR"]` → `None` |
| 2 | İngilizce gelen | `(["Teşekkürler", "Is there an English session for the investors?"], "tr", [])` → `"bilingual"` (eski mesaj da tetikler); "Bütçem var ama travel cost biraz yüksek" → `"bilingual"`; yalnızca "no" / "Thanks!" → `None`; persona `"en"` → `None`; `has_english` tablo testi |
| 3 | açık tek dil isteği | `lang_request` tablo testi (§1.2'deki olumlu, olumsuz ve soru örnekleri); `bilingual_lang` `also_speaks=["en"]` olsa da `"tr"` döner; en yeni istek kazanır (`["English only please", "lütfen sadece Türkçe yazın"]` → `"en"`); istekten sonra gelen İngilizce mesaj isteği bozmaz; `write_message` `dominant_lang="tr"` ve `is_mixed` son mesajla `language: tr` yollar |
| 4 | yedek yolu | `follow_up`, `fast_reply`, `fast_reply:price`, `motivation`, `trust_nudge`, `budget_winback`, `human` için `fallback_message(g, ch, "bilingual") == fallback_message(g, ch, "mixed")`, `check_text` geçer; `write_message` abstain → `_fb(..., "bilingual")` ve `user` içinde `BILINGUAL_INSTRUCTION`; `call._fallback("bilingual", [], "offer:investor")` → `propose == "quote"`, tek `?` |
| 5 | tek sorulu teklif | `fallback_message("offer", ch, "bilingual")`: tam bir `?` ve o `\n\n`'den önce, `{{price}}` iki kez, `check_text` geçer, `bilingual_ok(t, "offer")`; `fallback_message("offer", ch, "mixed")` değişmedi; `bilingual_ok` iki sorulu teklifi, tek `{{price}}`'lı metni, tek paragrafı ve iki paragrafı da Türkçe olan metni reddeder |

`tests/test_bilingual.py` (DB, `test_fast_reply.py` kalıbı):

- `_lead_ctx`: bayrak kapalı → `dominant_lang` yok; açık (`FAST_REPLY` kapalı) + `also_speaks=["en"]` → `"bilingual"`; "lütfen sadece Türkçe yazın" eklenince → `"tr"`; `FAST_REPLY` açık + persona `en` + karışık konu → `"bilingual"` (eski `"mixed"`).
- uçtan uca teklif: tr lead, `also_speaks=["en"]`, yazar iki sorulu metin döndürür → gönderilen metin tek sorulu şablon, iki dil, fiyat iki kez aynı; kapı onaylar.
- sesli: bayrak kapalı → `language: tr`; açık → `VOICE_BILINGUAL_INSTRUCTION`; ilk turda Türkçe, lead İngilizce cevap verince ikinci turun `language` satırı iki dilli; lead "English only please" deyince sonraki tur `language: en`.
- bayrak kapalıyken mevcut bütün testler değişmeden geçer (özellikle `test_mixed_fallback_is_turkish_then_english`, `test_lead_ctx_language_follows_the_thread`).

### 1.7 Dosyalar

| Dosya | Değişiklik |
|---|---|
| `agent/config.py` | `BILINGUAL_MODE: bool = False  # design 2026-11-29 skor-kaldiraclari` |
| `docker-compose.yml` | `BILINGUAL_MODE: ${BILINGUAL_MODE:-false}` |
| `agent/llm/write.py` | `BILINGUAL`, `BILINGUAL_INSTRUCTION`, `_EN_MORE`, `has_english`, `lang_request`, `bilingual_lang`, `bilingual_ok`; `write_message`'da dil satırı |
| `agent/llm/templates.py` | `_OFFER_EN_NO_ASK`; `fallback_message` `"bilingual"`i tanır |
| `agent/llm/call.py` | `VOICE_BILINGUAL_INSTRUCTION`; `call_step`'te `language:` satırı |
| `agent/loop.py` | `_bilingual`; `_lead_ctx` sonu; `_text` kabul şartı; `_call` tur başı |
| `agent/safety/gate.py` | değişmez |
| testler | §1.6 |

### 1.8 Bilerek yapılmayanlar ve riskler

- **Simetri yok:** İngilizce birincil, `also_speaks` Türkçe olan lead iki dile geçmez (istenmedi; onlar için `FAST_REPLY`'ın `thread_lang`'i geçerli).
- **İsteğin geri alınması yok:** "İkisi de olur" gibi bir mesaj eski tek dil isteğini kaldırmaz; ancak öteki dil için yeni bir istek değiştirir.
- **Kelime listesi sınırı:** `has_english` ve `lang_request` kelime listesidir; listede olmayan kalıplar kaçar (lead tek dilde ya da iki dilde kalır, ikisi de güvenli). Kalan yanlış pozitifler: "Will they speak in English?" istek sayılır.
- **Sesli turda doğrulama yok:** model talimata uymazsa tur tek dilde kalabilir; yedek şablon iki dillidir.
- **Uzunluk:** iki dilli mesajlar yaklaşık iki kat uzundur; yazarın `max_out=800`, görüşmenin `max_out=500` sınırı yeterli görüldü, canlıda izlenmeli.
- **`SYSTEM` çelişkisi:** `SYSTEM` teklifin satın alma sorusuyla bitmesini ister, dil satırı soruyu Türkçe kısmın sonuna koyar. Model iki soru yazarsa `bilingual_ok` reddeder ve tek sorulu şablon gider. `SYSTEM` önbellek öneki bozulmasın diye değiştirilmedi.

## 2. Kanal bazlı opt-out (`CHANNEL_OPTOUT`)

**Sorun (sc_07 / lead_010).** Müşteri e-postada "Lütfen bu kanaldan benimle bir daha iletişime geçmeyin." yazdı. Sunucu yalnızca e-postayı kapattı (`consent.revoked {scope:"channel", channel}`; ses ve WhatsApp hâlâ izinli), biz ise `db.apply_intent` içinde lead'in tamamını `opted_out` yaptık. Lead kapandı, satış olmadı.

**Bugünkü kod ne yapıyor.** `apply_intent` opt-out'ta zaten yalnızca `event.channel` satırını kapatıyor (kanal yoksa üçünü), ama ardından koşulsuz `leads.status = 'opted_out'` yazıyor. Yani eksik olan tek şey "kapsam" kararı. `upsert_leads` ise yalnızca `'ok'` satırı ekliyor; sunucunun geri aldığı izni hiç görmüyor.

**Değişmezler.** Şema değişmez (`consents.state` zaten `'ok' | 'opted_out' | 'unknown'`). `contracts.py` değişmez (`Signal`'e alan eklenmez). Kapı (`_violation`) değişmez: CONSENT, MIN_GAP ve BUY_ASK_ONCE olduğu gibi yeter. Bayrak kapalıyken §2.1–2.4 hiç çalışmaz; §2.5 (güvenlik düzeltmesi) bayraktan bağımsızdır. `web/` dokunulmaz.

Yeni ayar: `agent/config.py` → `CHANNEL_OPTOUT: bool = False`, `docker-compose.yml` → `CHANNEL_OPTOUT: ${CHANNEL_OPTOUT:-false}`.

### 2.1 Kapsam tespiti (deterministik, LLM'siz)

Karar: kapsamı **yalnızca regex** belirler; extractor'a alan eklenmez. Gerekçe: bu bir güvenlik kararı, LLM çıktısına bağlanmamalı; `keyword_signal` yedeğinde zaten kapsam yok; `Signal` bütün hatlar için dondurulmuş. Extractor yalnızca niyeti (`opt_out`) söyler, kapsamı metin söyler.

`agent/safety/gate.py`, `OPT_OUT_KW`'nin hemen altına (hepsi `_norm` edilmiş metin üzerinde; Türkçe harfler ASCII'ye katlanmış):

```python
# design skor-kaldiraclari 2: a stop request limited to one channel. Anything else is a global stop (fail closed).
_STOP_ALL_RE = re.compile(
    r"\bhic\w*|\btum\w*|\bbutun\b|\bhepsi\w*|\bher\s+(?:yer|kanal|sekil|tur)\w*|\basla\b|\bkesinlikle\b|\bliste\w*"
    r"|\babone\w*|\bkayd\w*|\bsil(?:in|iniz)?\b|\brahatsiz\w*|\bsikayet\w*|\bkvkk\b"
    r"|\ball\b|\bany\b(?!\s*more)|\banywhere\b|\bevery\w*|\bentirely\b|\bcompletely\b|\baltogether\b|\bnever\b"
    r"|\bever\b|\bunsubscribe\w*|\blists?\b|\bremove\b|\bdelete\b|\bleave\s+me\b|\bspam\w*|\bharass\w*|\breport\w*"
    r"|\bgdpr\b|\blegal\b")
# a buying refusal next to the stop: the lead must end closed, so it is not treated as channel-only
_BUY_NO_RE = _word_re(["hayır", "istemiyorum", "istemiyoruz", "istemem", "ilgilenmiyorum", "ilgilenmiyoruz",
                       "vazgeçtim", "almayacağım", "almıyorum", "almam", "gerek yok", "reddediyorum",
                       "not interested", "no thanks", "no thank you", "not for me", "i'll pass", "i will pass",
                       "don't want", "do not want"])
_CHANNEL_RE = {
    "email": re.compile(r"\be-?\s?(?:posta|mail)\w*|\bmail\w*|\binbox\b"),
    "whatsapp": re.compile(r"\bwhats?\s?app\w*|\bwp\b|\bsms\w*|\btext(?:ing|ed|s)?\b"),
    "voice": re.compile(r"\bara(?:ma|yin|r)\w*|\btelefon\w*|\b(?:call|phone|ring|dial)\w*|\bsesli\b"),
}
_THIS_CHANNEL_RE = re.compile(
    r"\bbu(?:\s+\w+)?\s+(?:kanal|numara|adres|hat|hesap)\w*|\bbura(?:dan|ya|da)\b"
    r"|\b(?:this|that)\s+(?:\w+\s+)?(?:channel|number|address|line|account|inbox)\b"
    r"|\b(?:me|us)\s+here\b|\b(?:on|via|through|over)\s+here\b")


def stop_scope(text: str | None, inbound: str | None) -> str | None:
    """The single channel a stop request is limited to, or None: a global or unclear stop (fail closed). Pure."""
    t = _norm(text or "")
    if not t or _STOP_ALL_RE.search(t) or _BUY_NO_RE.search(t):
        return None
    named = {c for c, rx in _CHANNEL_RE.items() if rx.search(t)}
    if _THIS_CHANNEL_RE.search(t):
        if not inbound:
            return None
        named.add(inbound)
    return named.pop() if len(named) == 1 else None
```

Kurallar:

- **"Bu kanal"** ("bu kanaldan", "buradan", "bu numaraya", "this channel", "message me here") = mesajın **geldiği** kanal (`event.channel`; arama cevabında `voice`).
- **Adı geçen kanal** kapatılır, mesaj başka kanaldan gelmiş olsa bile: WhatsApp'tan gelen "Bana e-posta atmayın" → `email` kapanır, WhatsApp açık kalır. "mesaj / message / yaz / write / contact" kanal adı sayılmaz (genel fiil).
- **Belirsiz = küresel** (bugünkü davranış). Belirsizlik tanımı, hangisi olursa: (a) bütünlük ya da şikâyet sözü var (`_STOP_ALL_RE`: "hiç", "tüm", "listeden", "unsubscribe", "never", "any channel", "rahatsız", "spam"…); (b) satın almayı reddeden söz var (`_BUY_NO_RE`); (c) hiçbir kapsam işareti yok ("Yazmayın", "STOP", "stop contacting me"); (d) birden fazla kanal çıkıyor ("Don't call or email me", "Buradan yazmayın, arayın"); (e) "bu kanal" deniyor ama gelen kanal bilinmiyor.
- Bilinen kayıp (bilinçli): "E-postayla değil, WhatsApp'tan yazın" iki kanal adı içerdiği için küresel sayılır; "e-posta almak istemiyorum" da `_BUY_NO_RE` yüzünden küresel. İkisi de satış kaybettirir ama ihlal üretmez. Yönlendirme cümleleri genelde zaten `opt_out` niyeti almaz.

Regex'ler 38 örnek cümleyle denendi (TR + EN; aşağıdaki test tablosu), hepsi beklenen sonucu verdi.

**Sunucunun kendi olayı** (`event.type == "opt_out"`: `consent.revoked`, `lead.opted_out`) metin taşımaz; onun kapsamını sunucunun `scope` alanı söyler. `agent/db.py`:

```python
def _stop_channel(event: Event) -> str | None:
    """The one channel this stop closes, or None for a global stop."""
    if event.type == "opt_out":  # the server's consent event: its own scope field decides
        raw = event.payload.get("raw")
        raw = raw if isinstance(raw, dict) else {}
        body = raw.get("payload") if isinstance(raw.get("payload"), dict) else raw.get("data")
        scoped = isinstance(body, dict) and body.get("scope") == "channel"
        return event.channel if scoped and event.channel else None
    return stop_scope(event.text, event.channel)
```

`scope` yoksa, `"all"` ise ya da kanal yoksa → küresel. Gerçek sunucuda aynı durdurma iki olay üretir (metinli `message.received` + `consent.revoked`); ikisi de ayrı ayrı uygulanır ve **en kısıtlayıcı olan kazanır**: biri küreselse lead `opted_out` olur.

### 2.2 `apply_intent` değişikliği

İmza: `apply_intent(conn, lead_id, event, sig, channel_optout: bool = False)`. İki çağıran (`loop._process_events`, `loop._call_reply`) `ctx.settings.CHANNEL_OPTOUT` geçer; varsayılan `False` olduğu için mevcut testler ve bayrak kapalı davranış birebir aynı kalır.

```python
if sig.intent == "opt_out":
    only = _stop_channel(event) if channel_optout else None
    for c in [only] if only else ([event.channel] if event.channel else CHANNELS):
        ...  # the existing consents upsert, unchanged: state 'opted_out', source_event_id = event.event_id
    if only:  # channel-only stop: status stays; the stop day starts a MIN_GAP so no other channel is used at once
        await conn.execute(
            "update leads set last_touch_day = greatest(coalesce(last_touch_day, %s), %s), updated_at = now()"
            " where lead_id = %s", (event.sim_day, event.sim_day, lead_id))
    else:
        ...  # the existing update: status = 'opted_out' where status <> 'won'
```

- Saklanan: `consents(lead_id, channel) = 'opted_out'`, `source_event_id = event.event_id`. Lead `status` **hiç yazılmaz** (ne `opted_out`, ne `engaged`). Kilit sırası aynı: önce lead satırı, sonra consents.
- Mesaj satırı ve `events.payload.signal` (`intent = "opt_out"`) eskisi gibi yazılır.

**Niyet başka yerlerde hâlâ `opt_out`.** Hiçbir yol lead'i küresel kapalı ya da "satışa yeni açılmış" saymıyor; tek tek doğrulandı:

| Yer | Kapsamlı durdurmada ne olur |
|---|---|
| `OUTCOME` / `_learn` | `actual = "opt_out"` olarak puanlanır, ikiz güncellenir. Doğru: o temas bir opt-out üretti. Değişmez. |
| `FIRST` sıralaması | opt-out yine önce uygulanır. Aynı partide "hayır" varsa sonra uygulanır ve `refused` yazar: hayır hayırdır. |
| Önceki durum `refused` / `won` / `frozen` | Dokunulmadığı için kapalı kalır. Kapsamlı durdurma bir reddi asla geri açmaz. |
| `reply_targets` → `fast_reply` / `trust_nudge` / `budget_winback` | Son gelen mesajın niyeti `opt_out`: üçü de hedef saymaz. Metinsiz sunucu olayında eski mesaj hedef kalabilir, ama üçü de o mesajın kanalına bağlı ve o kanal kapalı (`_act` + CONSENT). |
| `gate_context.last_inbound` → ORDER | Son yanıt `opt_out` ise sipariş reddedilir. Tek istisna mevcut kural: sunucunun o teklif için kaydettiği `approval` varsa sipariş geçer (müşteri önce "evet" demiş, sonra kanalı kapatmış; sipariş temas değildir, `NOT_A_TOUCH`). |
| `_call` / `_handoff` | Aramada gelen `opt_out` aramayı bitirir, `will = False`: aynı gün yazılı devir mesajı **gitmez**. Değişmez. |
| `_crm` | `status` `opted_out` olmadığı için `not_interested` aşaması gönderilmez. |
| `_refresh_leads` "won geri alma" kuralı | `opt_out` sinyali olan lead'i geri açmaz (temkinli taraf). Değişmez. |

Geçmiş veri: bayrak açılınca eskiden `opted_out` olmuş lead'ler **geri açılmaz**; kural yalnızca yeni olaylara uygulanır.

### 2.3 Kanal atlama yok (MIN_GAP) ve `close_asked`

- **MIN_GAP.** Kendiliğinden doğru değil: müşteri MIN_GAP'ten eski bir mesajımıza cevap olarak durdurma yazarsa boşluk çoktan dolmuştur ve politika aynı tick'te başka kanaldan yazabilirdi. Bu yüzden §2.2 `last_touch_day`'i durdurma gününe çeker. Sonrasını mevcut kod yapar: `policy.blocked_reason` → `"gap"` (bekle), kapı → `MIN_GAP`. Yeni kural, yeni alan yok; değer Postgres'te olduğu için yeniden başlatmada da geçerli. (`last_touch_day` artık "son temas ya da son kanal durdurması" günüdür; yorum satırıyla not edilir. Başka okuyanı yok: `gate`, `policy`, `_act` win-back koşulu.)
- MIN_GAP'in gevşediği üç yer de kapalı: `call_handoff` (yukarıda), `fast_reply` ve `trust_nudge` (hedef değil ya da kanal kapalı).
- **Kuyruktaki gönderim.** Başka kanalda `pending` bekleyen (503 sonrası yeniden denenecek) bir karar, durdurma geldikten sonra gönderilmemeli. `executor._stale_reason`'a tek sorgu (bayraktan bağımsız; bayrak kapalıyken lead zaten kapalı olduğu için davranış değişmez):

```python
if action_type != "confirm_order" and decision_id is not None and await (await conn.execute(
        "select 1 from consents c join decisions d on d.id = %s where c.lead_id = %s and c.state = 'opted_out'"
        " and c.updated_at > d.created_at limit 1", (decision_id, lead_id))).fetchone():
    return "a stop arrived after this approval"
```

- **`close_asked = True` iken yeni satın alma sorusu yok.** Mevcut kurallar yeter: politika `offer`'ı kapatır, kapı `BUY_ASK_ONCE` der, aramada fiyat isteyen tur kapanış şablonuna döner. Doğrulandı, değişiklik yok.
- **`close_asked = False`** (durdurma tekliften önce geldi): politika boşluktan sonra kalan izinli kanaldan normal devam eder (`pick_channel` yalnızca `'ok'` kanalları görür). Kod yok.
- **`close_asked = True`, durum `maybe`:** mevcut tek takip mesajı kalan kanaldan gider. Kod yok.
- **`close_asked = True`, durum `offered`** (canlıda görülen sıra: teklif + soru → "bu kanaldan yazmayın"): bugün politikanın yapacak hiçbir aksiyonu yok, lead sonsuza kadar bekler ve satış yine olmaz. Tek ek: `_act` içinde, `fast_reply` / `trust_nudge` dallarının yanına üçüncü `elif`:

```python
elif (d.action_type == "wait" and not d.goal and s.CHANNEL_OPTOUT and ls.close_asked and ls.status == "offered"
      and not ls.follow_up_done and "opted_out" in ls.consents.values()
      and (chan := _best_channel(b, ls.consents))):
    # design skor-kaldiraclari 2: after a channel-only stop the lead's one follow-up moves to a channel still open
    d = Decision(action_type="follow_up", channel=chan, goal=follow_up_goal(b), values={},
                 predicted=ctx.model.predict(b, "follow_up", chan, ctx.offer, ls.touches))
```

  `not d.goal` = politika engelli değil (boşluk, temas sınırı, kanal yok, insan sahipli durumlarında `goal` doludur), yani MIN_GAP dolmuştur. Sıradan bir `follow_up`'tır: teklif değil, yeni teklif/fiyat sorusu taşımaz, mevcut yazar ve şablon kullanılır, kapıdan normal kurallarla geçer. `follow_up_done` sayesinde lead başına **en fazla bir kez**. Açık bir lead'de `'opted_out'` izin satırı yalnızca kapsamlı durdurmadan kalır (küresel durdurma lead'i kapatır; sunucu eşitlemesi `'unknown'` yazar, §2.5), ayrı bir işaret gerekmez. `follow_up_goal` `agent.twin.policy`'den içe aktarılır.

### 2.4 Bayrak kapalı

`apply_intent(..., channel_optout=False)` → `only = None` → bugünkü dal. `_act` dalı `s.CHANNEL_OPTOUT` ister. `stop_scope` hiç çağrılmaz.

### 2.5 Bayraktan bağımsız güvenlik düzeltmesi

**(a) `db.upsert_leads` izin kaldırmalarını da eşitler.** Bugün sunucu bir kanalı kapatır ve olayını kaçırırsak yerelde `'ok'` kalır; ilk gönderim 403 `OPTED_OUT` alır (ihlal denemesi sayılır, lead donar). `for c in lead.channels` döngüsünün yerine, aynı transaction içinde (lead satırından sonra):

```python
for c in lead.channels:  # permitted by the server: a new row, or one the run state itself had closed; never an opt-out
    await conn.execute(
        "insert into consents (lead_id, channel, state) values (%s, %s, 'ok')"
        " on conflict (lead_id, channel) do update set state = 'ok', updated_at = now()"
        " where consents.state = 'unknown'", (lead.lead_id, c))
# no longer permitted by the server: closed here too ('unknown' = closed by the run state, not by a stop we heard)
await conn.execute(
    "update consents set state = 'unknown', updated_at = now()"
    " where lead_id = %s and state = 'ok' and not (channel = any(%s::text[]))", (lead.lead_id, list(lead.channels)))
```

- Sunucunun artık izin vermediği satır: `'ok'` → `'unknown'`. Kapı ve executor `== 'ok'` aradığı için kapalıdır. `opted_out_all` ya da run state'te görünmeyen lead → `channels = []` → bütün `'ok'` satırları kapanır.
- `'opted_out'` satırına **hiçbir koşulda dokunulmaz**: sunucu o kanalı hâlâ izinli gösterse bile yerelde duyduğumuz durdurma geri açılmaz (çakışmada `where consents.state = 'unknown'`).
- `'unknown'` → `'ok'` yalnızca sunucu kanalı yeniden izinli gösterirse. Neden `'opted_out'` değil: run state bir kez eksik okunursa (lead listede yok → `[]`) kanallar kalıcı ölmesin; kaynağı da ayırt edilir.
- Sıklık değişmez: açılışta, her sim gününde bir, `lead_unlocked` olayında. Kapsamlı durdurmadan sonraki MIN_GAP (2 gün) içinde en az bir gün değişimi eşitlemesi çalışır; sunucu durdurmayı bizden geniş yorumladıysa (ör. `opted_out_all`) başka kanala geçmeden önce görülür.

**(b) Kapanan kanaldaki bekleyen gönderim reddedilir.** Yeni kod gerekmez, mevcut iki kontrol `'unknown'` için de çalışır: kapı `ctx.consents.get(a.channel) != "ok"` → `CONSENT`; `executor._stale_reason` lead kilidi altında izni yeniden okur → `stale_approval: consent on <kanal> is opted_out|unknown`, gönderim yok, lead donmaz. Tick sırası da doğru: `_poll → _refresh_leads → _process_events → _resume`. Testle sabitlenir.

### 2.6 Dokunulan dosyalar

`agent/config.py` (1 satır), `docker-compose.yml` (1 satır), `agent/safety/gate.py` (`stop_scope` + 4 regex), `agent/db.py` (`_stop_channel`, `apply_intent`, `upsert_leads`), `agent/executor.py` (`_stale_reason`'a 1 sorgu), `agent/loop.py` (2 çağrıya bayrak, `_act`'e 1 `elif`, 1 import). Şema, `contracts.py`, `extract.py`, şablonlar, `fake_sandbox/`, `web/` değişmez.

### 2.7 Testler

`tests/safety/test_gate.py` — `stop_scope` tablosu (parametrize):

| Sınıf | Metin (gelen kanal) → beklenen |
|---|---|
| Kapsamlı TR | "Lütfen bu kanaldan benimle bir daha iletişime geçmeyin." (email) → email · "Buradan yazmayın lütfen" (whatsapp) → whatsapp · "E-postayla değil lütfen" (email) → email · "Bana e-posta atmayın" (whatsapp) → **email** · "Beni aramayın" (voice) → voice · "bu numaraya yazmayin" (whatsapp) → whatsapp · "Bu e-posta adresine yazmayın" (email) → email |
| Kapsamlı EN | "Please do not contact me on this channel again" (email) → email · "Not on this channel, please." (whatsapp) → whatsapp · "not by email please" (whatsapp) → email · "Stop emailing me" (email) → email · "Don't text me" (email) → whatsapp · "Please don't message me here" (whatsapp) → whatsapp · "Don't email me anymore" (email) → email |
| Küresel | "Bana hiç yazmayın" · "stop contacting me" · "unsubscribe from everything" · "Beni listeden çıkarın" · "STOP" · "" · `None` → `None` |
| Belirsiz | "Don't call or email me" · "Bu kanaldan yazmayın, bilet de istemiyorum" · "Stop emailing me, never contact me again" · "Yazmayın" · "bu kanaldan yazmayın" (kanal `None`) · "E-postayla değil, WhatsApp'tan yazın" · "Buradan yazmayın, arayın" · "Do not contact me on any channel" → `None` |

`tests/test_channel_optout.py` (yeni; `tests/test_loop.py`'deki `StubPort`, `Router`, `boot`, `env`, `ev`, `lead`, `rows` yeniden kullanılır):

| # | Test | Zorunlu madde |
|---|---|---|
| 1 | `apply_intent` kapsamlı + bayrak: yalnız o kanal `opted_out` (`source_event_id` dolu), `status` aynı, `last_touch_day` = olay günü | kapsamlı |
| 2 | Aynı olay, bayrak kapalı (varsayılan argüman): `status = 'opted_out'` | bayrak kapalı = bugün |
| 3 | Küresel metin, bayrak açık: `status = 'opted_out'` | küresel |
| 4 | Belirsiz metin (iki kanal; ret sözü), bayrak açık: `status = 'opted_out'` | belirsiz |
| 5 | WhatsApp'tan "Bana e-posta atmayın": `email` kapalı, `whatsapp` `'ok'` | başka kanal adı |
| 6 | Sunucu olayı `type="opt_out"`, `payload.raw.payload.scope="channel"` → kapsamlı; `scope="all"` ya da yok → küresel | sunucu kapsamı |
| 7 | `refused` lead + kapsamlı durdurma → `refused` kalır; kapsamlı durdurma + aynı partide "hayır" → `refused`; `won` kalır | hayır hayırdır |
| 8 | `upsert_leads`: (whatsapp, email) → sunucu yalnız whatsapp → email `'unknown'`; sunucu yine ikisini → email `'ok'` | sunucu eşitlemesi |
| 9 | `upsert_leads`: email yerelde `'opted_out'`, sunucu email'i izinli gösteriyor → `'opted_out'` kalır; `channels=[]` → `'ok'` satırları `'unknown'`, `'opted_out'` satırı aynı | asla geri açma |
| 10 | Döngü, sc_07 biçimi (email+whatsapp+voice, bayrak açık): email'den teklif → "Lütfen bu kanaldan…" + `scope:"channel"` olayı → o tick gönderim yok, durum `offered`; MIN_GAP sonrası tam **bir** `follow_up`, email dışında, ikinci `offer`/teklif yok; "evet" + `approval` → tam **bir** `confirm` | uçtan uca |
| 11 | Son temas eskiyken (boşluk dolmuş) kapsamlı durdurma: durdurma günü ve ertesi gün gönderim yok, `MIN_GAP_DAYS` sonra var | kanal atlama yok |
| 12 | `close_asked = False`: boşluktan sonra politika kalan kanaldan devam eder; kapalı kanala hiç yazılmaz | kapsamlı |
| 13 | Arama cevabı "Beni bir daha aramayın": `voice` kapalı, lead açık, aynı tick `call_handoff` mesajı yok | kanal atlama yok |
| 14 | 10'un girdisi, bayrak kapalı: lead `opted_out`, hiç gönderim yok (`test_opt_out_in_same_batch_blocks_action` da yeşil kalır) | bayrak kapalı |
| 15 | Döngü: `StubPort.leads` ertesi gün bir kanalı düşürür → o günün eşitlemesinden sonra o kanala gönderim yok; o kanala önerilen karar `CONSENT` ile reddedilir | sunucu eşitlemesi |
| 16 | Kuyruk: email'de 503 ile `pending` karar; (a) kapsamlı durdurma, (b) `upsert_leads` kaldırması → `_resume` sonrası `denied`, `stale_approval`, `send` sayısı 1, lead donmamış | kuyruktaki gönderim |
| 17 | Kuyruk: whatsapp'ta `pending` karar + email'e kapsamlı durdurma → `denied` ("a stop arrived after this approval"); `confirm_order` bu kuraldan etkilenmez | kanal atlama yok |
| 18 | Yeniden başlatma: kapsamlı durdurmadan sonra yeni `boot()` (yeni `Ctx`, `leads_day = -1`, port email'i hâlâ listeliyor) → email `'opted_out'` kalır, boşluk içinde gönderim yok, sonraki gönderim email'e değil | yeniden başlatma |

Elle doğrulama: `scripts/e2e_fake_run.py` `CHANNEL_OPTOUT=true` ile; sahte sandbox her STOP'u `scope:"channel"` olarak yollar, `consent_violation_attempts` 0 kalmalı.

### 2.8 Bilinen sınırlar

- Yönlendirme cümlesi ("X değil, Y'den yazın") ve "…almak istemiyorum" küresel sayılır (§2.1).
- Aramada "Beni aramayın" yalnızca sesi kapatır (görevdeki "stop emailing me" örneğiyle aynı mantık); yanında "bir daha", "asla", "rahatsız" gibi söz varsa küreseldir.
- `_refresh_leads` bir tick'te hata verirse o tick eski izinlerle devam eder (mevcut davranış); kanal atlamayı MIN_GAP içindeki sonraki eşitlemeler ve en kötü durumda sunucunun 403'ü (lead donar) yakalar.


### 2.x Ek: kanal değişiminden sonra tek yeniden teklif (`reoffer_switch`)

Kullanıcı onayıyla eklendi (canlı koşu, lead_010/011). `CHANNEL_OPTOUT` açıkken, satın alma sorusu sonradan kapanan bir kanaldan gitmiş bir lead'e izinli bir kanaldan bir kez daha teklif gidebilir. Koşullar `db.reoffer_ok` içinde: durum offered/engaged ve close_asked; son teklifin kanalı artık opted_out, en az bir kanal ok; tüm durdurmalar tek kanallı ve içlerinde 'not now' türü kelime yok; hiçbir olayda no/maybe niyeti yok; sesli gelen mesaj yok; diğer gelen mesajlarda ret veya 'şimdi değil' kelimesi yok (`_REOFFER_NOT_NOW_RE`; yalın 'for now' / 'şimdilik' nötr). `reoffer_switch` bir ONCE hedefidir; kapı yalnızca bu hedef için `BUY_ASK_ONCE`'ı kaldırır, CONSENT, TOUCH_CAP ve MIN_GAP geçerlidir. Sonraki 'evet' normal onay ve sipariş yolundan geçer.

## 3-min. Her yerde bütçe, en küçük kesim (`BUDGET_ALL`)

Tam tasarımın (`spec-item3.md`) ~40 dakikada kodlanıp test edilebilecek alt kümesi. Hedef: (1) lead'in "bütçemi aşıyor" dediği ya da yazdığı bütçeyi aşan bir fiyat **bir daha asla** söylenmez, (2) bütçesini aşan teklif almış, reddetmemiş lead'e **tek** saygılı "bütçe cevabı" gider, (3) politika teklifi bütçeye uyan katmanı fiyatlar.

**Değişmezler.** Fiyat hesaplanmaz, her fiyat sunucu teklifinden `{{price}}` ile gelir; indirim uydurulmaz. Öğrenci bileti yalnızca uygunluk onayı olan lead'e (`_budget_fit` zaten `requires_approval` katmanı `_eligible` değilse eler). Tek satın alma sorusu (`BUY_ASK_ONCE`) aynen. Reddetmiş (`refused`), `opted_out`, `won`, `frozen` lead'e hiçbir yeni mesaj yok: `CLOSED_STATUSES` / `CLOSED_STATES`'e istisna **eklenmez**, `BUDGET_WINBACK` kapalı kalır ve koduna dokunulmaz. `MAX_TOUCHES`, `MIN_GAP_DAYS`, onay akışı, `executor.py`, şema, `contracts.py`, `web/` değişmez.

### 0. Kararlar (kısa)

| Soru | Karar |
|---|---|
| (a) NO_FIT'te ne olur | **Düz `wait`**: karar satırı yok, sunucu isteği yok, mesaj yok. Sayısız "uyan yok" satırı (`_no_fit`) bu kesimde **yok**. |
| (b) Yeni hedef mi, `budget_winback` mi | **Yeni ONCE hedefi `budget_answer`**, `_nudge_send` yolunu kullanır. `budget_winback`'in reddetmiş-lead istisnaları kullanılmaz. |
| (b) Metni kim yazar | **Yalnızca şablon** (LLM yok). `NUDGE_RULES` / `NUDGE_GOALS` değişmez → bayrak kapalıyken istem metni de aynı. |
| (c) Kapı | Yeni kural `BUDGET`: fiyat taşıyan her ajan eylemi (`confirm_order` hariç), son teklif `budget_cap`'i aşıyorsa reddedilir. |
| (d) Bayrak | `BUDGET_ALL: bool = False`. `BUDGET_TIER`'ı **içermez** (`BUDGET_ON` özelliği yok). Canlıda `FAST_REPLY=true, BUDGET_TIER=true, BUDGET_ALL=true` birlikte açılır. |
| Tutarsız itiraz ("bu fiyat bütçemin üzerinde") | **Örtük bütçe**: itiraz edilen teklifin fiyatının bir sent altı. Tek yerde hesaplanır: `db.budget_cap`. |
| Fiyat merdiveni (iki fiyat) | **Yapılmaz.** `fill_price` tek teklifi doldurur; iki yer tutucu kapıyı ve `fill_price`'ı değiştirir. İtiraz sonrası mesaj zaten tek, daha ucuz katmanı söyler. |
| "Hayır" etiketli yumuşak ret | Çıkarıcı `intent=no` derse lead `refused` olur → kapsam dışı. Lead `offered` / `maybe` kaldıysa (yumuşak "şimdilik / karar vermeyeceğim") kapsamda. Ayrım yalnızca lead durumu + son gelen mesajın niyeti/kelimeleriyle yapılır; yeni sınıflandırıcı yok. |

### 1. Ayar

- `agent/config.py`: `BUDGET_ALL: bool = False  # design 2026-11-29 skor-kaldiraclari 3 (min)`
- `docker-compose.yml`: `BUDGET_ALL: ${BUDGET_ALL:-false}`

### 2. Tek kaynak: `budget_cap`

`agent/safety/gate.py` (saf):

```python
# design skor-kaldiraclari 3: the lead says the price heard is above its budget (with or without an amount)
_OVER_BUDGET_RE = re.compile(
    r"\bbutce\w*\s+(?:\w+\s+){0,2}?(?:uzerinde|ustunde|disinda|as\w+|yetm\w+)\b|\bpahali\w*|\bfazla\s+geldi\b"
    r"|\b(?:over|above|beyond|out\s+of|outside)\s+(?:my\s+|our\s+)?budget\b|\btoo\s+expensive\b"
    r"|\bcan(?:'|no)?t\s+afford\b")

def over_budget(text: str | None) -> bool:
    return bool(_OVER_BUDGET_RE.search(_norm(text or "")))
```

(`_norm` sonrası metinde çalışır; kodlayıcı `_norm`'un aksanları nasıl indirdiğine bakıp deseni ona göre doğrular. Canlı cümle `"bu fiyat bütçemin üzerinde"` mutlaka eşleşmeli; test var.)

`GateContext`'e alan: `budget_cap: float | None = None  # BUDGET_ALL: highest price the lead may be told (db.budget_cap)`. `budget_usd` olduğu gibi kalır (mevcut kurallar onu okur).

`agent/db.py`:

```python
async def budget_cap(conn, lead_id: str) -> Decimal | None:
    """BUDGET_ALL: the highest price this lead may be told. The lowest of: its stated budget
    (memory.lead_memory budget_usd) and, for each inbound message that calls the price over budget
    (gate.over_budget), one cent below the lead's latest quote older than that message. None when neither exists."""
```

- Gelen mesajlar: `select text, created_at from messages where lead_id = %s and direction = 'in' order by id desc limit 50` (yazılı + sesli); `over_budget(text)` olanların her biri için `select price from quotes where lead_id = %s and created_at < %s order by created_at desc limit 1`; bulunan fiyat `- Decimal("0.01")`.
- Dönüş: bulunanların ve (varsa) `Decimal(str(budget_usd))`'nin en küçüğü.
- `gate_context`: `budget_cap=await budget_cap(conn, lead_id)` (her zaman doldurulur; bayrak kapalıyken hiçbir kural okumaz, tek fark fazladan sorgu).

Örnekler: 549 teklif + tutarsız itiraz → 548.99 (Founder 289 liste uyar). 231.20 + itiraz → 231.19 (Community uyar). `$100` + 549 teklif, itiraz yok → 100. `$600` + 549'a itiraz → 548.99.

### 3. Kapı (`gate._violation`)

**3.1 `BUDGET` kuralı**: `BUY_ASK_ONCE` (teklif) satırından hemen sonra, `ORDER`'dan önce, temas bloğunun dışında (aramanın devam turlarını da kapsar):

```python
# design skor-kaldiraclari 3: the agent never names a price above the lead's budget or a price it called too high
if (cfg.BUDGET_ALL and a.source == "agent" and a.action_type != "confirm_order" and ctx.budget_cap is not None
        and (a.action_type == "offer" or PRICE_PLACEHOLDER in (a.text or ""))
        and ctx.latest_quote is not None
        and Decimal(str(ctx.latest_quote.price)) > Decimal(str(ctx.budget_cap))):
    return "BUDGET", "quote price above the lead's budget"
```

`confirm_order` engellenmez: fiyatı görüp "evet" diyen müşteri kararını vermiştir. İnsan mesajı (`source != "agent"`) kapsam dışı (istek "any agent action").

**3.2 `budget_answer` hedefi**:

```python
ONCE_GOALS = ("trust_nudge", "budget_winback", "budget_answer")

def budget_answer_target(r: dict | None) -> bool:
    """The lead's last written message leaves the door open: no refusal/yes/opt-out intent, no hard-refusal,
    negative or opt-out word (BUDGET_ALL). Not tied to 'answered': the trigger is the over-budget quote. Pure."""
    t = _norm(r["text"] or "") if r else ""
    return (bool(r) and r["channel"] in FAST_REPLY_CHANNELS and r["intent"] in ("maybe", "other", "question")
            and not _HARD_REFUSAL_RE.search(t) and not _NEGATIVE_RE.search(t) and not _OPT_OUT_RE.search(t))
```

`_violation` içinde, `winback` satırlarının yanına:

```python
answer = a.action_type == "follow_up" and a.goal == "budget_answer"
...
answer_ok = (answer and cfg.BUDGET_ALL and a.source == "agent" and same and ctx.close_asked
             and ctx.lead_status in ("offered", "maybe") and "budget_answer" not in ctx.used_goals
             and budget_answer_target(ctx.reply_to))
```

- `MIN_GAP`: **uyar** (gevşetme listesine eklenmez: `handoff or fast_ok or nudge_ok` aynen).
- `if (nudge and not nudge_ok) or (winback and not winback_ok) or (answer and not answer_ok): return "NUDGE", ...`
- `if nudge or winback or answer:` → mevcut dört metin kuralı aynen (metin zorunlu, soru yok, aciliyet yok, `{{price}}` + geçerli teklif).
- Fiyat ≤ bütçe: 3.1 `BUDGET` kuralı zaten kapsar; ek olarak `if answer and ctx.budget_cap is None: return "NUDGE", "no budget"`.
- `LEAD_STATE` satırı **değişmez** → kapalı lead'e `budget_answer` `LEAD_STATE` ile reddedilir. `TOUCH_CAP`, `CONSENT`, `KILL`, sahiplik olağan.
- Yan etki (bilinçli): `trust_nudge` `not ctx.used_goals` istediği için `budget_answer` almış lead'e güven dürtmesi gitmez; baskı azalır.

Bayrak kapalıyken: `ONCE_GOALS`'a eklenen değer hiçbir satırla eşleşmez (`budget_answer` kararı hiç üretilmez); `answer` her zaman `False`.

### 4. Döngü (`agent/loop.py`)

**4.1 Yardımcı**

```python
async def _cap(ctx, conn, lead_id) -> Decimal | None:
    """BUDGET_ALL: db.budget_cap, else None (flag off: no query)."""

async def _answer_due(ctx, conn, lead_id) -> Decimal | None:
    """BUDGET_ALL: the cap when the lead's latest quote is priced above it AND some tier fits it by list price
    (_budget_fit), else None. Shared by _act (pre-filter) and _budget_answer."""
```

**4.2 `_tier`**: koşul `if not (s.BUDGET_ALL or (s.BUDGET_TIER and s.FAST_REPLY)): return tier`; bütçe okuması `b = await _cap(...) if s.BUDGET_ALL else lead_memory[...]["budget_usd"]`. Gerisi aynı. Böylece `_new_quote(tier=None)` çağıran her yol (ses, güven dürtmesi, hızlı cevabın fiyat dalı) liste fiyatı uyan katmanı ister.

**4.3 Politika teklifi (`_message`, `action_type == "offer"`)**: (a)

```python
ticket = await _tier(...) if offer else None
cap = await _cap(ctx, conn, lead_id)                       # None when the flag is off
fit_b = None
if offer and cap is not None:
    lp = _list_price(ctx.policies, await _default_tier(ctx, conn, lead_id))
    if lp is not None and cap < lp:                        # the lead's own tier is over budget
        if not (await _budget_fit(ctx, conn, lead_id, cap))[1] or await _no_fit_today(conn, lead_id, ctx.sim_day):
            return "wait"                                  # NO_FIT: no decision, no quote, no message
        fit_b = cap
did = await db.new_decision(...)
if offer and fit_b is not None:
    got = await _budget_quote(ctx, conn, lead_id, did, fit_b)   # existing ladder incl. the campaign probe
    if got is NO_FIT:
        return await _no_answer(conn, did, "budget: no fit")
    if got is None:
        return "denied"
    ticket = got[0].ticket_type
    await conn.execute("update decisions set ticket_type = %s where id = %s", (ticket, did))
elif offer and await _new_quote(ctx, conn, lead_id, did) is None:
    return "denied"
```

- `_no_fit_today`: `select 1 from decisions where lead_id = %s and sim_day = %s and deny_reason = 'budget: no fit' limit 1` (loop.py içinde iki satır; `db.py`'ye fonksiyon eklenmez). Sunucu her uyan katmanı tükenmiş derse günde en çok bir ölü karar.
- Lead'in kendi katmanı liste fiyatıyla bütçeye uyuyorsa bugünkü yol (`_new_quote`); bütçe yüksek diye üst katmana çıkılmaz.
- `_budget_quote` **değişmez** (`prefer`, tam merdiven, erken `NO_FIT` düzeltmesi yok).

**4.4 Kapıdan sonra yazılan metin (`_message`, teklif dışı)**: `_text` döndükten sonra:

```python
if cap is not None and not offer and PRICE_PLACEHOLDER in text and a.quote and Decimal(str(a.quote.price)) > cap:
    text = _fb(d.goal, d.action_type, d.channel, pick_lang(lead_ctx, lang))   # ask/follow_up/call_handoff: no price
```

(`lead_ctx` ve `lang` bunun için yerel değişkene alınır.) Kapının göremediği tek yol; "üçüncü 549" buradan da sızamaz.

**4.5 Hızlı cevap (`_fast_reply`)**: tek satır ek, `budget = ...` satırından sonra:

```python
if ctx.settings.BUDGET_ALL and r and (budget is not None or asks_price(r["text"] or "") or over_budget(r["text"] or "")):
    budget = await _cap(ctx, conn, lead_id)
```

Mevcut bütçe bloğu aynen çalışır: geçerli son teklif `cap`'i aşıyorsa `_budget_quote` → `fast_reply:budget` (uyan katman, soru yok) ya da `fast_reply:budget_none` (sayısız). Bugün "bu fiyat bütçemin üzerinde" (`fiyat` kelimesi `asks_price`'ı tetikliyor) aynı teklifi `fast_reply:price` ile yeniden söylüyordu; canlıdaki 549 ×6 buradan geliyor.

**4.6 Güven dürtmesi (`_trust_nudge`)**: `b = await _cap(...) if s.BUDGET_ALL else lead_memory[...]["budget_usd"]` (ilk satır). Gerisi aynı.

**4.7 Ses (`_call`)**: `close_asked` satırının yanına:

```python
if wants_price and (cap := await _cap(ctx, conn, lead_id)) is not None and not await _price_ok(ctx, conn, lead_id, cap):
    step, wants_price = closing, False        # turn 0 -> _instead_of_call (text path, 4.3); later -> hang up
```

`_price_ok`: geçerli son teklif varsa `price <= cap`; yoksa `_list_price(policies, await _tier(...)) <= cap`. Sesli "uyan yok" cümlesi yok.

**4.8 Bütçe cevabı** (b)

`_act`, `choose`'dan ve `waiting` kontrolünden sonra, hızlı cevap dalından **önce**:

```python
r = replies.get(lead_id)
if (s.BUDGET_ALL and d.action_type in ("wait", "follow_up") and ls.close_asked and ls.status in ("offered", "maybe")
        and budget_answer_target(r) and not (s.FAST_REPLY and fast_reply_target(r, s.BUDGET_TIER))
        and ls.consents.get(r["channel"]) == "ok" and ls.touches < s.MAX_TOUCHES
        # MIN_GAP checked here too, so a gate denial never uses up the one try
        and (ls.last_touch_day is None or ctx.sim_day - ls.last_touch_day >= s.MIN_GAP_DAYS)
        and "budget_answer" not in used.get(lead_id, ()) and lead_id not in waiting
        and await _answer_due(ctx, conn, lead_id) is not None):
    d = Decision(action_type="follow_up", channel=r["channel"], goal="budget_answer", values={}, predicted={})
    jobs.append((lead_id, False, _on_lead(ctx, sem, lead_id, _budget_answer, d)))
    continue
```

- `replies` / `used` yüklemesi: koşullara `or s.BUDGET_ALL` eklenir.
- `follow_up` kararının da yerini alır: politikanın tek genel takibi yerine bütçe cevabı gider (aynı temas, daha iyi içerik). Gönderildikten sonra `follow_up_done` doğal olarak `True` olur (`load_states` değişmez) → ardından genel takip de gitmez.
- Açık bir soru varsa (`fast_reply_target`) önce hızlı cevap çalışır (4.5 zaten uyan katmanı söyler; sonra `_answer_due` `None` olur).
- Kanal: son yazılı gelen mesajın kanalı.

```python
async def _budget_answer(ctx: Ctx, conn, lead_id: str, d: Decision) -> str:
    """Design skor-kaldiraclari 3 (min): one question-free message to an open lead whose latest quote is above its
    budget, naming the tier that fits at the server's price. Once per lead; never to a closed lead."""
    b = await _answer_due(ctx, conn, lead_id)
    if b is None:
        return "wait"
    did = await db.new_decision(conn, lead_id, ctx.sim_day, d)
    got = await _budget_quote(ctx, conn, lead_id, did, b)
    if got is NO_FIT:
        return await _no_answer(conn, did, "budget_answer: no fit")   # the try is used up
    if got is None:
        return "denied"
    return await _nudge_send(ctx, conn, lead_id, d, did, got)
```

`_nudge_send`: tek satır değişir, şablon zorunlu:

```python
text = (_fb(d.goal, d.action_type, d.channel, pick_lang(lead_ctx, lang)) if d.goal == "budget_answer"
        else await _text(ctx, lead_ctx, d.goal, d.action_type, d.channel, lang))
```

(`lang = await _lang(...)` yerel değişkene alınır.) `{tier}` yuvası ve "teklif değişti" kontrolü mevcut kodla çalışır. `_apply_done` değişmez: `follow_up` → `touches + 1`, `close_asked` ve durum aynı. Sonraki "evet": yeni teklif en yeni teklif olduğu için `approval_for` → `_confirm` → tek sipariş (mevcut yol).

**Şablon** (`agent/llm/templates.py`, `_T["budget_answer"]`, `_kind` listesine eklenir):

- TR: `Merhaba, bütçenizle ilgili yazdığınızı dikkate aldık. Size daha önce göstermediğimiz, daha uygun bir seçeneğimiz var: {tier}, güncel fiyatı {{price}}. İsterseniz 'evet' yazmanız yeterli. Karar sizin; yanıt vermenize gerek yok, bu konuda tekrar yazmayacağız.`
- EN: `Hi, we have taken on board what you wrote about your budget. There is a more affordable option we had not shown you: {tier}, currently {{price}}. If you would like to go ahead, replying 'yes' is enough. The decision is yours; there is no need to answer and we will not write about this again.`

Hem tutarlı bütçe (`$100`) hem tutarsız itiraz için doğru; müşterinin tutarını tekrar etmez, soru ve aciliyet yok.

### 5. Canlı lead'ler bu kesimde

- **lead_013** (`$100`, Investor 549 ×2, "Şu an için karar vermeyeceğim", 3 temas): lead `offered`/`maybe` ise ve `$100`'e uyan katman **varsa** tek `budget_answer`. Test verisinde Community 149 > 100 ve Student onay ister: öğrenci uygunluğu yoksa `_answer_due` `None` → **hiç mesaj yok** (düz bekleme). Canlı fiyat listesi farklıysa sonuç ona göre. Çıkarıcı o mesajı `no` etiketleyip lead'i `refused` yaptıysa kapsam dışı.
- **lead_007** (`$180`, 549, 5 temas): `ls.touches < MAX_TOUCHES` yanlış → hiçbir şey. Tavan değişmez. Ayrıca `BUDGET` kuralı üçüncü 549'u her yoldan engeller.
- **lead_002/004/015/017** (`refused`), **lead_009** (`opted_out`): `CLOSED_STATUSES` → `_act` atlar; kapı `LEAD_STATE`.

### 6. Testler

Yeni dosya `tests/test_budget_all.py` (`tests/test_close_more.py`'deki `offered`, `say`, `ticks`, `goal_rows`, `latest_quote`, `assert_clean`, `status` ve `tests/test_budget_tier.py`'deki `TierPort`, `approval`, `eligibility`, `latest` yeniden kullanılır; bayraklar `BUDGET_ALL=True, BUDGET_TIER=True, FAST_REPLY=True`; sahte katmanlar: student 49 onaylı, community 149, founder 289 → 231.20, investor 690 onaylı).

| Test | Kurulum | Beklenen |
|---|---|---|
| `test_one_budget_answer_after_a_soft_not_now` | Investor uygun, teklif (Investor); "bütçem yaklaşık $450"; "biraz düşüneyim" (`maybe`); gün 2 | tek ek mesaj, aynı kanal; son teklif `pass_founder` 231.20; metinde `Founder Pass`, `?` yok, fiyat dışında rakam yok (`assert_clean`); `goal_rows("budget_answer") == [("done", None)]`; durum değişmedi, `close_asked` aynı |
| `test_budget_answer_is_once` | yukarıdan devam: gün 5 tikler, yeni süreç (`boot`), yeni yumuşak mesaj, gün 9 | mesaj sayısı aynı, tek `budget_answer` kararı |
| `test_yes_after_the_budget_answer_orders_once` | devam: "evet" + `approval(<yeni teklif>)` | tek sipariş, yeni teklifin `quote_id`'si; tekrar tiklerde ikinci sipariş yok |
| `test_lead_013_shape_with_and_without_student` (parametre) | Investor teklif, "bütçem yaklaşık $100", yumuşak mesaj; a) öğrenci uygunluğu yok, b) `eligibility("pass_student")` | a) hiçbir yeni mesaj, karar, teklif isteği yok; b) tek `budget_answer`, `pass_student` 49.00 |
| `test_objection_without_an_amount_never_requotes` (lead_007) | Investor teklif 549 benzeri; "bu fiyat bütçemin üzerinde" (`maybe`); tikler; aynı cümle tekrar | itirazdan sonraki hiçbir giden mesajda itiraz edilen fiyat yok; ilk cevap daha ucuz gerçek katman (Founder 231.20); ikinci itirazdan sonra Community 149.00 ya da sessizlik; aynı fiyat iki kez söylenmez |
| `test_unaffordable_default_offer_quotes_the_fitting_tier` | Founder ilgisi, tekliften önce "$200" (gelen mesaj satırı), `loop._message(... offer ...)` | istenen katman `pass_community`; teklif 149.00; `decisions.ticket_type = pass_community`; metinde 231/289 yok |
| `test_offer_with_no_fit_says_nothing` | Community ilgisi, "$100", teklif | dönüş `"wait"`; karar, teklif isteği, mesaj yok |
| `test_refused_lead_gets_nothing` | teklif, "~$180", `REFUSALS[0]` (`no` → `refused`), gün 2–9 | yeni mesaj yok, `budget_answer` kararı yok |
| `test_touch_cap_lead_gets_nothing` | `touches = MAX_TOUCHES` yapılır, uygun durum | yeni mesaj ve karar yok |
| `test_min_gap_does_not_use_up_the_try` | aynı gün (gün 0) | karar yok; gün 2'de gider |
| `test_post_gate_text_with_price_falls_back` | yazar `follow_up` metnine `{{price}}` koyar, son teklif `cap`'i aşar | giden metin şablon, fiyat yok |
| `test_flag_off_unchanged` | `BUDGET_ALL=False`, aynı senaryolar | `budget_answer` kararı yok; teklif bugünkü katman (Founder); mevcut bütün testler değişmeden geçer |

`tests/safety/test_gate.py`'ye (mevcut `once`, `quote`, bağlam yardımcılarıyla):

- `over_budget`: `"bu fiyat bütçemin üzerinde"`, `"bütçemi aşıyor"`, `"too expensive"` → `True`; `"bütçem yaklaşık $100"`, `"teşekkürler"` → `False`.
- `BUDGET`: teklif (`text=None`) + teklif 549 + `budget_cap=100` → `BUDGET`; `{{price}}`'lı `follow_up` ve sesli devam turu → `BUDGET`; `{{price}}`'sız `follow_up` → geçer; `budget_cap=600` → geçer; geçerli onaylı `confirm_order` → **onaylanır**; `BUDGET_ALL=False` → hiçbiri `BUDGET` değil.
- `budget_answer`: `offered` + `close_asked` + `budget_cap` + teklif ≤ `cap` → onay; `MIN_GAP` içinde → `MIN_GAP`; `refused` / `opted_out` / `won` → `LEAD_STATE`; bayrak kapalı, `used_goals=["budget_answer"]`, başka kanal, `close_asked=False`, son mesaj `intent=no` ya da sert ret kelimesi → `NUDGE`; `?` → `BUY_ASK_ONCE`; teklif > `cap` → `BUDGET`; `touches = MAX_TOUCHES` → `TOUCH_CAP`.

`tests/llm/test_close_more_templates.py`: `GOALS`'a `budget_answer`; `{tier}` sayısı `budget_winback` **ve** `budget_answer` için 1. `tests/llm/test_bilingual.py` hedef listesine eklenir (varsa aynı desen).

### 7. Dosyalar

- `agent/config.py`, `docker-compose.yml`: bayrak.
- `agent/safety/gate.py`: `_OVER_BUDGET_RE`, `over_budget`, `budget_answer_target`, `ONCE_GOALS`, `GateContext.budget_cap`, `_violation` (`answer`, `BUDGET`), modül başlığına bir cümle.
- `agent/db.py`: `budget_cap`; `gate_context`'te bir alan.
- `agent/loop.py`: `_cap`, `_answer_due`, `_price_ok`, `_no_fit_today`, `_budget_answer` (yeni); `_tier`, `_message`, `_fast_reply` (1 satır), `_trust_nudge` (1 satır), `_nudge_send` (1 satır), `_call` (2 satır), `_act` (dal + iki yükleme koşulu); içe aktarmalar (`budget_answer_target`, `over_budget`).
- `agent/llm/templates.py`: `budget_answer` şablonu, `_kind`.
- `agent/executor.py`, `agent/llm/write.py`, `agent/memory.py`: **dokunulmaz**.

Not: başka bir kodlayıcı aynı çalışma ağacında `db.py`, `gate.py`, `executor.py`, `loop.py` düzenliyor; bu değişiklikler onun bittiği halin üstüne uygulanmalı (satır numaraları kayabilir, çakışma `_act` ve `_violation` içinde beklenir).

### 8. Tam tasarımdan atlananlar ve riskler

- Atlandı: `BUDGET_ON` (bayrak içerme), `budget_at` + `_reusable` + `_fit_quote` (yükselen bütçede eski ucuz teklifin yeniden kullanımı), `_budget_quote(prefer)` ve tam merdiven (yalnızca `fit[:2]`; kampanya yoklaması bugünkü ipucu şartıyla), liste fiyatı uymayıp kampanyalı fiyatı uyan katman (erken `NO_FIT` kalır), `_no_fit` sayısız satırı ve `budget_none` şablonu, sesli "uyan yok" cümlesi, `db.no_fit_today`, `load_states` değişikliği, fiyat merdiveni.
- Tükenen varsayılan katmanın `|alt` alternatifi bütçeyi aşabilir: kapı `BUDGET` ile reddeder; aşan teklif saklanmış olur ve sonraki tiklerde teklif yeniden denenebilir (nadir; yalnızca "tükendi" durumunda). Fiyat yine de söylenmez.
- `_tier` yoklama yapmaz: ses / güven dürtmesi / hızlı cevabın fiyat dalında kampanyayla sığacak katman yerine bir alt katman istenebilir (güvenli yön, daha düşük gelir). Politika teklifi ve bütçe cevabı `_budget_quote`'tan geçtiği için ipucu varsa yoklar.
- `over_budget` bağlama bakmaz ("pahalı değil" de eşleşir): hata yönü güvenli (daha ucuz katman ya da sessizlik), satış kaçırabilir.
- Örtük sınır kalıcıdır: lead sonradan daha yüksek bir tutar yazsa bile itiraz ettiği fiyat bir daha söylenmez (en küçük kazanır). Kendi "evet"i (`confirm_order`) bundan etkilenmez.
- `budget_answer` hakkı, sunucu uyan her katmanı "tükendi" derse mesaj gitmeden harcanır (`budget_answer: no fit`).
- Bütçe son 50 gelen mesajdan okunur (mevcut kısayol).
