# Teslim paketi (form açılınca kopyala-yapıştır)

Rakamlar: canlı koşu, 29.11 09:35 UTC ölçümü. Koşu bitince (11:20 UTC) güncellenir.

## Bağlantılar

| Alan | Değer |
|---|---|
| Canlı demo | http://f7iarhovkkyidqwfodytzmpy.31.70.83.9.sslip.io/ |
| Sunum (deck) | https://claude.ai/artifact/Xp9TgAbimhuU9qNZ4oKnFq |
| Kod | https://github.com/SuleymanEmirGergin/girco (şu an **private**; jüri erişimi isteniyorsa repo açılmalı ya da kişi eklenmeli) |
| Demo videosu | hazırlanıyor (11:30 UTC ilk sürüm) |

## Tek cümle

Homing, diaspora kurucularına bilet satan bir AI satış ajanı: model konuşur, karar vermez; olasılıkları her müşterinin dijital ikizi koyar, her aksiyon deterministik bir güvenlik kapısından geçer ve her sipariş müşterinin kendi evetine dayanır.

## Kısa açıklama (TR)

Homing, 1.000 sentetik diaspora kurucusuna sesli arama, WhatsApp ve e-posta üzerinden etkinlik bileti satar. Her müşteri için bir dijital ikiz tutar: cevaplardan çıkan sinyallerle Bayes güncellemesi yapar ve her temastan önce sor, teklif ver ya da bekle seçeneklerinin beklenen değerini hesaplar. Dil modeli yalnızca sinyal çıkarır ve metin yazar. Fiyatı, onayı ve göndermeyi koddaki kapı belirler: opt-out, temas sınırı, tek satın alma sorusu, sunucu teklifinden gelen fiyat ve garanti yasağı. Yatırımcı görüşmesi isteyen kurucuya söz verilmez, organizatöre gerçek bir başvuru açılır. Her ikizin tahmini gerçek cevapla Brier skoruyla ölçülür. CRM'de bir insan lead'i devralabilir, onun mesajı da aynı kapıdan geçer. Panel, yeni bir etkinlik fikrini 1.000 ikize sorup aranacak 3 kişiyi çıkarır.

## Short description (EN)

Homing is an AI sales agent that sold event tickets to 1,000 synthetic diaspora founders over voice, WhatsApp and email. Each lead has a digital twin updated by Bayes from every reply; before each touch the agent scores ask, offer and wait by expected value. The LLM only extracts signals and writes text. A deterministic gate decides: consent, touch caps, one buy question, prices only from server quotes, no guarantees. Investor-meeting requests become real matchmaking applications, never promises. Every twin prediction is scored against the real reply (Brier). Humans can take over a lead in the CRM and pass through the same gate.

## Sonuçlar (canlı koşu)

| Ölçüt | Değer |
|---|---|
| Sipariş | 197 / 1.000 lead (%20) |
| Net kâr | 38.524 USD (brüt 38.539 − LLM 14,86) |
| Senaryo değerlendirmesi | politika uyumu %100, teklif doğruluğu %100, rıza ihlali denemesi 0, çift sipariş 0 |
| Denetim günlüğü | 1 uyarı (seyahat iddiası, 02:31 UTC), kök sebebi kapatıldı |
| İkiz kalibrasyonu | Brier 0,29 → 0,26, 1.027 tahmin puanlandı |
| LLM maliyeti | 14,86 USD toplam, lead başına 0,015 USD |
| Eşleşme başvurusu | 52 (söz değil, başvuru) |

"Sıfır ihlal" yazılmaz. Gizli senaryolar için "geçti" yazılmaz.

## Ekip ve teknoloji

Python asyncio ajan, Postgres, Next.js CRM, Coolify üzerinde canlı. Ajanın LLM çağrıları organizatörün OpenAI kredisiyle, koddaki 130 USD tavanın altında.
