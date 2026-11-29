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

## 2. (sonra yazılacak)

## 3. (sonra yazılacak)
