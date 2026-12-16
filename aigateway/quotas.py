"""Machine rates for QUOTAS.md. Estimated USD is not a vendor invoice."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelQuota:
    """One row from the quotas card. Unknown free-tier caps stay None."""

    ear: str
    model: str
    unit: str
    usd_per_unit: float | None
    free_daily: str | None
    notes: str


# Keep aligned with aigateway/QUOTAS.md.
SCRIPT_QUOTAS: tuple[ModelQuota, ...] = (
    ModelQuota(
        ear="workers-ai whisper-large-v3-turbo",
        model="@cf/openai/whisper-large-v3-turbo",
        unit="audio_minute",
        usd_per_unit=0.000513,
        free_daily="10000 neurons (~214 audio minutes at 46.63 neurons/min)",
        notes="Neurons; free 10k/day then $0.011/1k Neurons on Workers Paid",
    ),
    ModelQuota(
        ear="assemblyai universal-2",
        model="universal-2",
        unit="audio_minute",
        usd_per_unit=0.0025,
        free_daily="vendor account credits",
        notes="$0.15/hour pre-recorded",
    ),
    ModelQuota(
        ear="gemini-2.5-flash",
        model="gemini-2.5-flash",
        unit="unknown",
        usd_per_unit=None,
        free_daily="project free-tier RPM/daily",
        notes="token list price; estimate needs usage on the reply",
    ),
    ModelQuota(
        ear="deepseek",
        model="deepseek",
        unit="unknown",
        usd_per_unit=None,
        free_daily="plan quota",
        notes="ASR list price; short wav chunks",
    ),
)

_BY_EAR = {row.ear: row for row in SCRIPT_QUOTAS}

# Cloudflare publishes ~46.63 Neurons per audio minute for whisper-large-v3-turbo.
WORKERS_NEURONS_PER_AUDIO_MINUTE = 46.63
WORKERS_USD_PER_1K_NEURONS = 0.011
WORKERS_FREE_NEURONS_PER_DAY = 10_000


def quota_for_ear(ear: str) -> ModelQuota | None:
    return _BY_EAR.get(ear)


def estimate_script_usd(ear: str, audio_seconds: float | None) -> float | None:
    """List-price estimate for one successful (or audio-billed) ear attempt.

    Returns None when the rate or the duration is unknown. Does not invent zero.
    """
    if audio_seconds is None or audio_seconds < 0:
        return None
    row = quota_for_ear(ear)
    if row is None or row.usd_per_unit is None or row.unit != "audio_minute":
        return None
    minutes = audio_seconds / 60.0
    return round(minutes * row.usd_per_unit, 6)


def workers_neurons(audio_seconds: float | None) -> float | None:
    if audio_seconds is None or audio_seconds < 0:
        return None
    return round((audio_seconds / 60.0) * WORKERS_NEURONS_PER_AUDIO_MINUTE, 3)
