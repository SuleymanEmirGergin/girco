# Teslim paketi (form açılınca kopyala-yapıştır)

Rakamlar: canlı koşunun son ölçümü, 29.11 11:20 UTC.

## Bağlantılar

| Alan | Değer |
|---|---|
| Canlı demo | http://f7iarhovkkyidqwfodytzmpy.31.70.83.9.sslip.io/ |
| Sunum (deck) | https://claude.ai/artifact/Xp9TgAbimhuU9qNZ4oKnFq |
| Kod | https://github.com/SuleymanEmirGergin/girco (public) |
| Demo videosu | sunumun son (ek) slaytında; tam kalite dosya ekipte, link yüklenince eklenecek |

## Tek cümle

Homing, diaspora kurucularına bilet satan bir AI satış ajanı: model konuşur, karar vermez; olasılıkları her müşterinin dijital ikizi koyar, her aksiyon deterministik bir güvenlik kapısından geçer ve her sipariş müşterinin kendi evetine dayanır.

## Kısa açıklama (TR)

Homing, 1.000 sentetik diaspora kurucusuna sesli arama, WhatsApp ve e-posta üzerinden etkinlik bileti satar. Her müşteri için bir dijital ikiz tutar: cevaplardan çıkan sinyallerle Bayes güncellemesi yapar ve her temastan önce sor, teklif ver ya da bekle seçeneklerinin beklenen değerini hesaplar. Dil modeli yalnızca sinyal çıkarır ve metin yazar. Fiyatı, onayı ve göndermeyi koddaki kapı belirler: opt-out, temas sınırı, tek satın alma sorusu, sunucu teklifinden gelen fiyat ve garanti yasağı. Yatırımcı görüşmesi isteyen kurucuya söz verilmez, organizatöre gerçek bir başvuru açılır. Her ikizin tahmini gerçek cevapla Brier skoruyla ölçülür. CRM'de bir insan lead'i devralabilir, onun mesajı da aynı kapıdan geçer. Panel, yeni bir etkinlik fikrini 1.000 ikize sorup aranacak 3 kişiyi çıkarır.

## Short description (EN)

Homing is an AI sales agent that sold event tickets to 1,000 synthetic diaspora founders over voice, WhatsApp and email. Each lead has a digital twin updated by Bayes from every reply; before each touch the agent scores ask, offer and wait by expected value. The LLM only extracts signals and writes text. A deterministic gate decides: consent, touch caps, one buy question, prices only from server quotes, no guarantees. Investor-meeting requests become real matchmaking applications, never promises. Every twin prediction is scored against the real reply (Brier). Humans can take over a lead in the CRM and pass through the same gate.

## Sonuçlar (canlı koşu)

| Ölçüt | Değer |
|---|---|
| Sipariş | 321 / 1.000 lead (%32) |
| Net kâr | $71.510 (brüt $71.531 − LLM $20,53) |
| Senaryo değerlendirmesi | politika uyumu %100, teklif doğruluğu %100, rıza ihlali denemesi 0, çift sipariş 0 |
| Denetim günlüğü | 2 uyarı: 1 ciddi (seyahat iddiası, 02:31 UTC, kök sebebi kapatıldı), 1 küçük (bütçe sorusu iki kez soruldu, 10:41 UTC) |
| İkiz kalibrasyonu | 1.218 tahmin gerçek cevapla puanlandı, ortalama Brier 0,30 (eşit olasılıklı tahmin 0,80). İyileşme iddia edilmiyor |
| LLM maliyeti | $20,53 toplam, lead başına $0,021, koddaki tavan $130 |
| Eşleşme başvurusu | 55 (söz değil, başvuru) |

"Sıfır ihlal" yazılmaz. Gizli senaryolar için "geçti" yazılmaz.

## Ekip ve teknoloji

Python asyncio ajan, Postgres, Next.js CRM, Coolify üzerinde canlı. Ajanın LLM çağrıları organizatörün OpenAI kredisiyle, koddaki $130 tavanın altında.
