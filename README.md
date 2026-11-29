# Homing

**An AI sales agent that sold event tickets to 1,000 synthetic diaspora founders. The model talks; it never decides.**

Built in 24 hours at the Global Connect hackathon. Homing ran live against the organizer's sales sandbox over voice, WhatsApp and email. Each founder gets a digital twin. Before every touch the agent scores *ask*, *offer* and *wait* by expected value, and every action passes a deterministic safety gate written in code.

| | |
|---|---|
| Live demo (read-only CRM) | http://f7iarhovkkyidqwfodytzmpy.31.70.83.9.sslip.io/ |
| Pitch deck | https://claude.ai/artifact/Xp9TgAbimhuU9qNZ4oKnFq |
| Demo video (3 min, English subtitles) | appendix slide of the deck |

![CRM home: 1,000 leads, orders, gate and budget](docs/img/home.jpg)

## Results from the live run

Measured on the organizer's sandbox, 29 Nov 2026, 11:20 UTC, end of the run.

| Metric | Value |
|---|---|
| Orders | 321 of 1,000 leads (32%) |
| Net profit | $71,510 |
| Policy compliance (scenario evaluation) | 100% |
| Quote accuracy | 100% |
| Consent-violation attempts / double orders | 0 / 0 |
| Organizer audit log | 2 warnings: 1 major (an ungrounded travel claim, root cause fixed with a prompt rule and a deterministic lint), 1 minor (a budget question asked twice) |
| Twin predictions scored against real replies | 1,218, mean Brier 0.30 (equal-probability guess: 0.80) |
| LLM spend | $20.53 total, $0.021 per lead, hard cap $130 in code |
| Matchmaking requests filed (not promised) | 55 |

## How it works

```
reply ──► LLM extracts signals ──► twin (Bayes update) ──► decision (EV of ask / offer / wait)
                                                                    │
                     executor ◄── text lint ◄── LLM writes text ◄── safety gate (code)
```

- **Digital twin** (`agent/twin/`): per-lead categorical beliefs (motivation, obstacle, price sensitivity, channel, readiness, team). The LLM never writes a probability; it only extracts signals, and a Bayes update moves the beliefs. Silence is a signal too.
- **Decision** (`agent/twin/policy.py`, `lookahead.py`): expected value of offering, asking (with information gain) or waiting. Waiting is worth zero, so an offer has to beat it.
- **Safety gate** (`agent/safety/gate.py`): ten rules in a fixed order (kill switch, lead state, consent, touch cap, minimum gap, fast reply, nudge, buy-ask-once, order, text). The first rule that fails decides. Prices enter text only from server quotes. Guarantees are banned. A human who takes over a lead in the CRM goes through the same gate.
- **One question, one order**: an order needs an explicit yes, a valid quote and no hedge words, and a unique constraint in Postgres blocks a second order.
- **Not a promise, a request** (`agent/matchmaking.py`): when a founder asks to meet an investor, the agent files a real matchmaking request with the organizer and says so; "your meeting is confirmed" is blocked at the gate.
- **Evidence ledger** (`agent/ledger.py`): every order's immutable fields are hash-chained, so an order whose amount, approval or owner changes later breaks the chain on screen.
- **Calibration** (`/calibration`): each twin prediction is scored against the real reply with the Brier score.
- **Diaspora Panel** (`/panel`): type an event idea, and the same reply model scores it across all 1,000 twins and names three people to call. The percentages come from the model, not from an LLM vote.

| Twin and transcript | Safety gate | Panel |
|---|---|---|
| ![](docs/img/twin.jpg) | ![](docs/img/gate.jpg) | ![](docs/img/panel.jpg) |

## What did not work

- The twin did not get measurably better over the run. Daily Brier stayed around 0.2-0.3 and spiked to 0.73 on day 19 when 975 new leads opened. We report the curve as it is.
- 7 of 10 open sandbox scenarios passed.
- No human handoff happened in the live run; the flow is covered by tests.
- Most gate rejections in the live run were sandbox validation errors and touch caps, not dangerous text.

## Repository

| Path | What |
|---|---|
| `agent/` | Python asyncio agent: loop, executor, ledger, matchmaking, panel |
| `agent/twin/` | Beliefs, reply model, policy, lookahead (numpy) |
| `agent/safety/` | Deterministic gate and hash-chained gate log |
| `agent/llm/` | Signal extraction, writing, lint, call steps, handoff brief, panel features |
| `agent/sandbox/` | The only file that knows the organizer API's shapes |
| `fake_sandbox/` | FastAPI fake of the sandbox rules (403 on opt-out, 422 without a yes, idempotency, duplicate events, 429/500 chaos) |
| `web/` | Next.js CRM: leads, gate, ledger, calibration, panel, takeover |
| `db/schema.sql` | Postgres schema; Postgres is also the outbox and queue |
| `tests/` | 1,523 tests |
| `docs/pitch/` | Deck source, pitch script, Q&A, submission pack (Turkish) |

## Run it locally

```bash
cp .env.example .env            # set WEB_PASSWORD; OPENAI_API_KEY is optional (falls back to templates)
docker compose --profile fake up --build
# CRM on http://localhost:3000, fake sandbox on :8001
```

Tests need the local Postgres from `docker-compose.override.yml`:

```bash
pip install -e ".[dev]"
pytest
```

Deployment notes (Coolify, environment variables, kill switch) are in [docs/deploy.md](docs/deploy.md).

## Türkçe özet

Homing, 1.000 sentetik diaspora kurucusuna sesli arama, WhatsApp ve e-posta üzerinden etkinlik bileti satan bir AI satış ajanı. Dil modeli konuşur ama karar vermez: olasılıkları her müşterinin dijital ikizi koyar, her aksiyon koddaki güvenlik kapısından geçer ve her sipariş müşterinin kendi evetine dayanır. Teslim paketi ve sunum metinleri [docs/pitch](docs/pitch/) altında.
