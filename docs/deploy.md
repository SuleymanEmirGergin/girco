# Dağıtım (Coolify)

## Kurulum
1. Coolify'da yeni kaynak: **Docker Compose** (Git deposu, build pack = Docker Compose).
2. Compose dosyası olarak yalnızca `docker-compose.yml` kullanılır. `docker-compose.override.yml` sadece yerel geliştirme içindir (Postgres 55433, web 3000, fake 8001 portlarını açar ve test veritabanını kurar). Coolify'da Postgres portu dışarı açılmaz.
3. Ortam değişkenlerini Coolify arayüzünde gir (aşağıda), deploy et.
4. Domain: yalnızca `web` servisine ver (port 3000), TLS'i Coolify (Traefik/Let's Encrypt) otomatik açar. `agent`, `postgres`, `fake` dışarı açılmaz.

## Ortam değişkenleri
Sır olanlar: **OPENAI_API_KEY**, **SANDBOX_API_KEY**, **WEB_PASSWORD** (zorunlu), **POSTGRES_PASSWORD**. Coolify'da "secret" işaretle.

| Değişken | Varsayılan |
|---|---|
| POSTGRES_PASSWORD | girco (prod'da güçlü bir değer ver; URL özel karakteri (@ : / # ? %) içermesin, DATABASE_URL içine gömülüyor; DB ilk açılmadan önce ayarla) |
| WEB_PASSWORD | zorunlu |
| OPENAI_API_KEY | boş (LLM yedek davranışa düşer) |
| SANDBOX_BASE_URL | http://fake:8001 |
| SANDBOX_API_KEY | boş |
| LLM_MODEL_SMALL / LLM_MODEL_MID | gpt-5-mini / gpt-5 |
| LLM_PRICE_SMALL_IN / _OUT, LLM_PRICE_MID_IN / _OUT | 0.25 / 2.0, 1.25 / 10.0 |
| C_OPT, C_TOUCH | 1.5, 0.03 |
| LLM_COST_CAP_USD | 130.0 |
| MAX_TOUCHES, MIN_GAP_DAYS, SIM_DAYS | 5, 2, 21 |
| CONCURRENCY, TICK_INTERVAL_S | 20, 0.0 |
| YES_MIN_CONFIDENCE, CANARY_LEADS, DEFAULT_LANG | 0.85, 0, tr |
| DAY_ADVANCE, CHAOS (yalnızca fake) | poll, boş |

## Kalıcı veri
- `pgdata` adlı volume Postgres verisini tutar; redeploy'da silinmez. Şema yalnızca boş volume'de bir kez kurulur.
- `control` volume'ü `/app/control` içindedir (KILL dosyası burada).

## KILL ve devam
```
docker compose exec agent touch /app/control/KILL   # agent durur, yeni eylem göndermez
docker compose exec agent rm /app/control/KILL      # devam
```
Coolify'da aynısı servisin Terminal sekmesinden yapılır.

## Fake sandbox'tan gerçeğe geçiş (yalnızca env)
`SANDBOX_BASE_URL` = gerçek sandbox adresi, `SANDBOX_API_KEY` = anahtar. Compose'da `fake` servisi `fake` profili olmadan zaten çalışmaz, agent ona bağımlı değildir. Değişkenleri güncelleyip yeniden deploy et.

## Yerel çalıştırma
```
WEB_PASSWORD=... docker compose --profile fake up --build -d
```
