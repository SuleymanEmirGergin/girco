from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str = "postgresql://girco:girco@localhost:55433/girco"
    SANDBOX_BASE_URL: str = "http://localhost:8001"
    SANDBOX_API_KEY: str = ""
    # ISO start of the run clock: sim_day 0. Empty: the run's started_at/created_at, else its clock.now at boot
    SANDBOX_EPOCH: str = ""
    # length of one sim day in real seconds: the contest runs 21 rounds in hours, not 21 calendar days
    DAY_SECONDS: int = 86400
    # quote with the best server-listed campaign (more yeses, less margin each); turn off if net profit suffers
    APPLY_CAMPAIGNS: bool = True
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = ""  # empty: api.openai.com. Wiro gateway: https://llm.wiro.ai/v1, key "<key>:<secret>"
    # shortcut: model ids and prices are placeholders, set them from the account's model list at build start
    LLM_MODEL_SMALL: str = "gpt-5-mini"
    LLM_MODEL_MID: str = "gpt-5"
    LLM_PRICE_SMALL_IN: float = 0.25  # USD per 1M tokens
    LLM_PRICE_SMALL_OUT: float = 2.0
    LLM_PRICE_MID_IN: float = 1.25
    LLM_PRICE_MID_OUT: float = 10.0
    LLM_REASONING: str = ""  # e.g. "low" for reasoning models; empty sends no reasoning field
    LLM_COST_CAP_USD: float = 130.0
    MAX_TOUCHES: int = 5
    MIN_GAP_DAYS: int = 2
    SIM_DAYS: int = 21
    C_OPT: float = 1.5
    C_TOUCH: float = 0.03
    CONCURRENCY: int = 20
    KILL_FILE: str = "KILL"
    DEFAULT_LANG: str = "tr"
    TICK_INTERVAL_S: float = 0.0
    YES_MIN_CONFIDENCE: float = 0.85
    CANARY_LEADS: int = 0  # 0 = off
    # design 2026-11-29 (4.7): off until each is opened in turn; off means exactly the old behaviour
    LEAD_MEMORY: bool = False
    CRM_FIELDS: bool = False
    CALL_HANDOFF: bool = False
    VOICE_ROTATION: bool = False
    MATCHMAKING: bool = False
    FAST_REPLY: bool = False  # design 2026-11-29 hizli-cevap
    EVAL_SNAPSHOTS: bool = False  # design 2026-11-29 skor-tablosu
    BUDGET_TIER: bool = False  # design 2026-11-29 butce-katman, only with FAST_REPLY
    TRUST_NUDGE: bool = False  # design 2026-11-29 daha-cok-satis
    BUDGET_WINBACK: bool = False  # design 2026-11-29 daha-cok-satis
    BILINGUAL_MODE: bool = False  # design 2026-11-29 skor-kaldiraclari
    BUDGET_ALL: bool = False  # design 2026-11-29 skor-kaldiraclari 3 (min)
    CHANNEL_OPTOUT: bool = False  # design 2026-11-29 skor-kaldiraclari 2
    POST_SALE: bool = False  # design 2026-11-29 satis-sonrasi


@lru_cache
def get_settings() -> Settings:
    return Settings()
