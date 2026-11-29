# Homing: jüri soru-cevap

Süslü parantezli değerler canlı run'dan doldurulacak.

**1. Bu işi aslında LLM yapmıyor mu? Yapay zekâ nerede?**
LLM dar işler yapıyor: gelen mesajdan niyet ve kategori çıkarıyor, seçilmiş aksiyonu cümleye döküyor, metni denetliyor, görüşmede sıradaki cümleyi öneriyor. Kime, hangi kanaldan, soru mu teklif mi diye karar veren kısım numpy'de: her lead için Bayesçi bir ikiz, ortak bir lojistik cevap modeli ve beklenen kâr hesabı. Hangi sorunun sorulacağını beklenen bilgi kazancı seçiyor. LLM ne olasılık yazıyor ne aksiyon seçiyor.
Kaynak: `agent/twin/policy.py` (`choose`, `candidates`, `eig`), `agent/twin/beliefs.py` (`update`), `agent/llm/extract.py` (`extract_signal`), `agent/llm/write.py` (`write_message`)

**2. İkizin öğrendiğini nereden biliyorsunuz? Modeli yine kendi modelinizle ölçmüyor musunuz?**
Ajanın seçtiği her temastan önce tahmin kaydediliyor: evet, belki, hayır, opt-out, sessizlik. Müşterinin gerçek cevabı gelince bu tahmin Brier skoruyla puanlanıyor, iki gün ses çıkmazsa sessizlik olarak. Yani hakem bizim modelimiz değil, müşterinin kendi cevabı. Beş sonuçta her birine eşit olasılık veren tahmin 0,8 alır, düşük olan iyidir. İlk gün ortalama 0,22, son gün 0,24. Model 14. günde gerçek sonuçlarla yeniden fit edildi. Model tabanlı tekrar oynatmayı kanıt diye sunmuyoruz.
Kaynak: `agent/twin/response_model.py` (`brier`, `ResponseModel.refit`), `agent/db.py` (cevapta Brier), `agent/loop.py` (`_mark_silence`, `_refit`), `web/lib/db.ts` (`getBrierSeries`)

**3. LLM bir toplantı sözü verir ya da fiyat uydurursa ne olur?**
Gidemez. Yazar fiyatı yalnızca `{{price}}` yer tutucusuyla yazabiliyor, onu da sunucunun teklifinden kapı dolduruyor. Çıktıda tek bir rakam varsa onaylı şablona dönülüyor. Kapı başka her para tutarını regex'le, "garanti", "%100", "risksiz", "görüşmeniz ayarlandı" gibi ifadeleri Türkçe ve İngilizce listeyle reddediyor. Küçük modelle ikinci bir denetim de var ama son söz deterministik kodda. Kapının reddettiği iddia sayısı: 0.
Kaynak: `agent/safety/gate.py` (`check_text`, `fill_price`, `BANNED_PHRASES`), `agent/loop.py` (`_text`), `agent/llm/lint.py` (`lint_text`)

**4. Müşteri "belki", "hayır" ya da "bir daha yazmayın" derse?**
Opt-out her turda her şeyden önce işleniyor, lead kapanıyor ve kapı bir daha temas ettirmiyor. Olaylar işlenemediyse o tur hiçbir şey gönderilmiyor. "Hayır" tek seferde lead'i kapatıyor. Teklife "belki" diyene tek bir takip gidiyor, ikizin en olası engeline göre. Satın alma sorusu ikinci kez sorulmuyor, kapı `BUY_ASK_ONCE` ile engelliyor.
Kaynak: `agent/loop.py` (`tick`, `_process_events`, `FIRST`), `agent/db.py` (`apply_intent`), `agent/twin/policy.py` (`gates`, `follow_up_goal`), `agent/safety/gate.py` (`_violation`)

**5. Neden A/B kontrol grubu yok?**
Hedef net kârdı ve bir grubu bilerek ikizsiz bırakmak satış kaybetmek demekti. Pratik sebep de vardı: kod bitene kadar bütün lead'lere dokunulmuş olacaktı, kontrol koluna girecek temiz lead kalmıyordu. "İkiz olmasaydı" simülasyonunu da reddettik, model kendini puanlamış olurdu. O yüzden ikizin kârı ne kadar artırdığını nedensel olarak iddia etmiyoruz. Gösterdiğimiz kanıt gerçek cevaplardaki Brier.
Kaynak: `docs/superpowers/specs/2026-11-28-girco-design.md` ("Kontrol grubu yok"), `docs/superpowers/specs/2026-11-29-ayrisan-ozellik-design.md` (§2)

**6. Lead başına maliyet ne? LLM harcaması kontrolden çıkmaz mı?**
LLM'e toplam 20,53 dolar gitti, temas edilen lead başına $0,021. Tavan kodda, 130 dolar: her çağrıdan önce en kötü durum maliyeti kilit altında ayrılıyor, paralel çağrılar tavanı aşamıyor, harcama okunamazsa çağrı yapılmıyor. Tavana gelinirse agent durmuyor, şablonlara ve anahtar kelimeyle sinyal çıkarmaya düşüyor. Politika da her teması ve opt-out riskini kârdan düşüyor, o yüzden boşuna mesaj atmıyor.
Kaynak: `agent/llm/provider.py` (`LLM.parse`), `agent/config.py` (`LLM_COST_CAP_USD`, `C_TOUCH`, `C_OPT`), `agent/llm/templates.py` (`keyword_signal`), `agent/twin/policy.py` (`v_offer`)

**7. 100 bin lead'e, gerçek WhatsApp ve e-postaya nasıl çıkar?**
İkiz ve karar hesabı numpy ile yapılıyor, lead başına kapalı formda birkaç işlem, LLM çağrısı yok. Dış dünyaya dokunan tek yer `SandboxPort` arayüzü ve tek bir adaptör dosyası. Gerçek kanal için o dosya değişir, kapı ve outbox aynı kalır. Darboğaz LLM maliyeti ve kanal hız limiti, ikisi de ayarda. Dürüst sınır: bugün tek worker her turda bütün lead'leri tarıyor. 100 binde lead'leri bölüp birden çok worker gerekir, bunu test etmedik.
Kaynak: `agent/contracts.py` (`SandboxPort`), `agent/sandbox/client.py`, `agent/twin/policy.py` (`candidates`, `eig`), `agent/loop.py` (`_act`)

**8. Bir insan lead'i devralınca ne oluyor?**
"Devral"a basınca lead'in sahibi insan oluyor. Kapı ajanın aksiyonunu reddediyor, outbox'ta bekleyenler de gönderilmiyor. Devralana ikizin inançlarından bir brifing çıkıyor: motivasyon, engel, izinler, söylenmemesi gerekenler. İnsanın yazdığı mesaj da aynı kapıdan geçiyor, ona da fiyat yazdırmıyor, garanti dedirtmiyor. Gelen cevaplar ikizi beslemeye devam ediyor. Canlı run'da devir yapılmadı, akış testlerle doğrulandı.
Kaynak: `agent/loop.py` (`_human_commands`, `_human_message`, `_ensure_brief`), `agent/safety/gate.py` (`_violation`), `agent/executor.py` (`_stale_reason`), `agent/llm/brief.py`

**9. Panel'deki yüzdeler bir LLM oylaması değil mi?**
Değil. LLM yalnızca yazılan fikri cevap modelinin zaten bildiği özelliklere çeviriyor: hangi motivasyona hitap ediyor, fiyat, seyahat, süre. Yüzdeleri aynı lojistik model, run'da fit edilmiş ağırlıklarla, her lead'in son inancı üzerinden hesaplıyor. İtirazları LLM özetliyor ama yalnızca müşterilerin gerçek mesajlarından, bölgelere dengeli seçilmiş 40 parçadan. Sınırı açık: bu bir model tahmini, isabeti Brier'ı kadar.
Kaynak: `agent/panel.py` (`answer_panel`, `_offer`, `_snippets`), `agent/llm/panel.py` (`idea_features`, `objections`), `web/app/panel/page.tsx`

**10. Bu etkinliğin dışında ne işe yarar?**
Kalıp şu: LLM önerir, deterministik kod karar verir, her ret kayda geçer. Uyum kuralı sıkı her satış ve takip işine taşınır: etkinlik bileti, eğitim kaydı, B2B randevu. Panel de bir fikri piyasaya çıkmadan, konuşmalardan öğrenmiş ikizlere sormayı sağlıyor. Bunu yalnızca sentetik müşterilerle gösterdik, gerçek müşteride ölçmedik.
Kaynak: `agent/safety/gate.py` (`check`, `ApprovedAction`), `agent/executor.py`, `agent/panel.py`

**11. Üretimde ne bozulur? Çift mesaj, yarım sipariş, acil durdurma?**
Her yazmanın `Idempotency-Key`'i lead, aksiyon ve karar numarasından türüyor. Outbox gövdeyi ve hash'ini saklıyor, tekrar deneme bayt bayt aynı istek. Geçici hatada 1-2-4-8-16 saniye arayla deniyor, sonra dead letter. 403 ve 422 hiç tekrar denenmiyor, lead donduruluyor. Veritabanında lead başına tek sipariş kısıtı var, zaman aşımına uğrayan sipariş "belirsiz" işaretleniyor. KILL dosyası konunca tur atlanıyor, gitmek üzere olan istek geri alınıyor.
Kaynak: `agent/executor.py` (`_dispatch_locked`, `BACKOFF_S`, `_close`), `agent/safety/gate.py` (`idem_key`), `agent/loop.py` (`_paused`), `db/schema.sql` (`orders`), `docs/sandbox/mapping.md` (§1)

**12. Eşleşme başvurusu ile toplantı sözü arasındaki fark ne?**
Müşteri kendi cümlesiyle yatırımcı görüşmesi isterse agent söz vermiyor, organizatöre gerçek bir `POST /matchmaking-requests` açıyor. Slotu ikizin motivasyon inancına göre seçiyor. Sonraki mesajda yazar tek bir bilgi alıyor: başvuru iletildi, karar organizatörde. "Görüşmeniz ayarlandı" türü cümleler kapıda yasak, lead sayfasında da "Başvurudur, kesinleşmiş görüşme değildir." yazıyor. Lead başına tek başvuru. Toplam 55.
Kaynak: `agent/matchmaking.py` (`wants_meeting`, `pick_slot`, `run`, `REQUESTED`), `agent/safety/gate.py` (`BANNED_PHRASES`), `web/app/leads/[id]/page.tsx`

**13. Gizli senaryoları geçtiniz mi?**
Bilmiyoruz, ölçmedik. Sonucu organizatörün değerlendirmesi söyleyecek. Açık senaryolardan hangilerini hedeflediğimizi yazılı tuttuk: opt-out, stok, idempotency, kanallar arası bağlam, görüşme sonrası devir, iki dilli yazım, garanti vermeme. Açık senaryo raporu (29.11 11:19 UTC): 10 senaryonun 7'si geçti, politika uyumu %100, teklif doğruluğu %100, çift sipariş 0, rıza ihlali denemesi 0.
Kaynak: `docs/superpowers/specs/2026-11-29-ayrisan-ozellik-design.md` (§1.3), `docs/sandbox/mapping.md` (§7)

**14. Gerçek veri var mı? Gizlilik nasıl?**
Gerçek kişi yok, bütün müşteriler organizatörün sentetik personaları. Veri kendi sunucumuzdaki Postgres'te. Dışarı yalnızca LLM çağrıları ve organizatörün API'si gidiyor. Müşteri mesajı her istemde güvenilmez veri diye işaretli, içindeki talimat uygulanmıyor. Organizatöre giden notta e-posta ve telefon ayıklanıyor. Gerçek müşteride KVKK ve GDPR için ayrıca iş gerekir, yaptık demiyoruz.
Kaynak: `agent/llm/extract.py` (`SYSTEM`), `agent/matchmaking.py` (`note_for`, `_CONTACT`), `agent/memory.py` (`writer_view`)

**15. Yanlış anlaşılmış bir "evet" sipariş açar mı?**
İki anahtar gerekiyor. Kapımız son mesajın en az 0,85 güvenle evet olmasını, içinde "belki", "ama", "sonra" gibi çekince ya da olumsuzluk bulunmamasını, evetin son tekliften sonra gelmesini ve teklifin süresinin dolmamasını istiyor. Sunucunun o teklif için kaydettiği müşteri onayı yoksa sipariş hiç denenmiyor. Görüşmede yalnızca fiyatın söylendiği tura verilen evet sayılıyor. Senaryo değerlendirmesinde rıza ihlali denemesi 0, çift sipariş 0. Denetim günlüğünde 2 uyarı: 1 ciddi (seyahat iddiası, kök sebebi kapatıldı), 1 küçük (bütçe sorusu iki kez soruldu).
Kaynak: `agent/safety/gate.py` (`_order_violation`, `has_hedge`), `agent/loop.py` (`_confirm`, `_call`), `docs/sandbox/mapping.md` (§1 `call_turn`, §7)

**16. Hiç hata yaptınız mı?**

Evet, iki kez. Ciddi olanı şu: saat 02:31 UTC'de giden bir e-posta, biletin seyahat masraflarını kapsamadığını söyledi. Bu bilgi organizatörün verdiği etkinlik bilgilerinde yoktu. Bunu kendi kapımız yakalamadı, organizatörün denetim günlüğünde `policy_linter` kuralının `ungrounded_travel_claim` uyarısı olarak gördük. Kök sebep şuydu: istemde seyahat ve biletin kapsamı için ayrı bir sınır yoktu, kapı da bu konuyu kontrol etmiyordu. Düzeltme iki katmanlı. İlk katman istemde: yazar ve arama ajanı, bilete neyin dahil olduğunu ya da uçuş, otel, vize, transfer ve seyahat masrafını ancak o bilgi etkinlik metninde aynen geçiyorsa söyleyebilir. İkinci katman kodda: kapı her metni gönderilmeden önce deterministik bir kontrolden geçiriyor. Metinde seyahat terimi ya da "dahil, hariç, kapsar" gibi bir kapsam ifadesi varsa ve organizatörün metninde karşılığı yoksa mesaj reddediliyor. Senaryo değerlendirmesi (`/dev/evaluate`) ise %100 politika uyumu ve 0 rıza ihlali gösteriyor. Bu yüzden sahnede "sıfır ihlal" demiyoruz, iki kaynağı birlikte söylüyoruz. İkinci uyarı küçük (minor): 10:41 UTC'de bir müşteriye bütçe sorusu ikinci kez soruldu (`repeat_question_budget`).

Kaynak: organizatör denetim günlüğü (`policy_linter`, `ungrounded_travel_claim`, 02:31 UTC), `agent/sandbox/client.py` (`_facts`), `agent/llm/write.py` ve `agent/llm/call.py` (istem kuralı), `agent/safety/gate.py` (`ungrounded_travel`), `agent/loop.py` (kontrolün çağrıldığı yer). Seyahat düzeltmesi main'e girdi (commit 9d89a11). "Kapattık" demeden önce canlı sürümün bu commit'i içerdiği kontrol edilir.

## Sahneden önce koordinatöre notlar

1. Canlı run'da karar tek adımlı beklenen değerle veriliyor (`agent/loop.py`, `choose(...)` ileri bakışsız). 64 parçacıklı Monte Carlo ileri bakış kodda var ama yalnız testlerde çalışıyor. Sahnede "Monte Carlo karar veriyor" denmez. Ana sayfadaki "paralel gelecekler" küçük grafiği, son kararın olası sonuç dağılımını gösterir.
2. `gate_log` yalnız retleri kaydediyor. `/gate` sayfasındaki "Onay" kutusu bu yüzden 0 görünür. Sahnede Onay'a işaret edilmez, "Ret" ve "Kural bazında ret" gösterilir.
3. İki ayrı zincir var. Kapı logu ret kayıtlarını zincirliyor: `/gate` "Zincir sağlam" hapını ve "Bağlantı ve head kontrol edildi." satırını gösteriyor. Kanıt Defteri (`/ledger`) ise organizatördeki her siparişin değişmez alanlarını (tutar, onay, sahip) hash’liyor. Geçmiş bir sipariş sonradan değişir ya da kaybolursa zincir kopuyor. Aynı sayfa her siparişi bizim kaydımızla ve müşterinin evetiyle eşliyor (29.11 11:20 UTC ölçümü: 321 / 321). Sahnede ikisi karıştırılmaz, "defter kapı kayıtlarını zincirler" denmez.
4. Cevap modelinde 5 sonuç var (evet, belki, hayır, opt-out, sessizlik). Soru ve diğer cevaplar "belki" sayılıyor. İnsan mesajı, onay, devir ve görüşmenin devam turları Brier'a girmiyor.
5. Panel'de fikri özelliklere çeviren adım orta modelde çalışıyor. Panel raporunda devir brifingi yok, "Aranacak 3 kişi" lead sayfasına götürüyor.
6. V0 tekrar oynatma kodda yok. Hiçbir cevapta "ikizsiz şu kadar kazanırdık" denmez.
7. Lead sayısı: dev run'da 24 lead vardı. Canlı run'daki sayı 1.000 olarak teyit edilip söylenir.
8. Soru 12 yalnız `MATCHMAKING` bayrağı canlıda açıksa böyle cevaplanır. Kapalıysa: "Görüşme sözü veren cümleleri kapı reddediyor, başvuru özelliği hazır ama bu run'da kapalıydı."
