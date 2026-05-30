"""Combine per-timeframe analysis into a multi-timeframe (MTF) view."""

from __future__ import annotations

from typing import Any

# Weight each timeframe's contribution to the overall directional bias.
# Higher timeframes dominate the bias; lower timeframes refine entries.
TF_WEIGHT = {
    "W1": 3.0,
    "D1": 2.5,
    "H4": 2.0,
    "H1": 1.5,
    "M30": 1.0,
    "M15": 0.8,
    "M5": 0.5,
    "M1": 0.3,
}

# Timeframes used to set higher-timeframe directional bias.
HTF = {"W1", "D1", "H4"}
# Timeframes used to time entries.
LTF = {"M15", "M5", "M1"}


def _dir_value(trend: str) -> int:
    return {"bullish": 1, "bearish": -1}.get(trend, 0)


def combine(per_tf: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-timeframe analysis into an MTF bias + confidence.

    Args:
        per_tf: mapping of timeframe -> analysis dict (must contain ``smc.trend``).

    Returns a dict with ``htf_bias``, ``score``, ``confidence`` and per-group
    summaries.
    """
    weighted = 0.0
    total_weight = 0.0
    htf_score = 0.0
    htf_weight = 0.0
    ltf_score = 0.0
    ltf_weight = 0.0
    aligned = 0
    counted = 0

    for tf, analysis in per_tf.items():
        trend = analysis.get("smc", {}).get("trend", "ranging")
        weight = TF_WEIGHT.get(tf, 1.0)
        val = _dir_value(trend)
        weighted += val * weight
        total_weight += weight
        if val != 0:
            counted += 1
        if tf in HTF:
            htf_score += val * weight
            htf_weight += weight
        if tf in LTF:
            ltf_score += val * weight
            ltf_weight += weight

    score = weighted / total_weight if total_weight else 0.0
    if score > 0.15:
        bias = "bullish"
    elif score < -0.15:
        bias = "bearish"
    else:
        bias = "neutral"

    # Confidence reflects both the strength of the score and TF agreement.
    bias_val = _dir_value(bias)
    if bias_val != 0:
        for _tf, analysis in per_tf.items():
            if _dir_value(analysis.get("smc", {}).get("trend", "")) == bias_val:
                aligned += 1
    agreement = aligned / counted if counted else 0.0
    confidence = round(min(abs(score) * 0.6 + agreement * 0.4, 1.0), 3)

    return {
        "htf_bias": bias,
        "score": round(score, 3),
        "confidence": confidence,
        "htf_direction": _bucket_dir(htf_score, htf_weight),
        "ltf_direction": _bucket_dir(ltf_score, ltf_weight),
        "aligned_timeframes": aligned,
        "counted_timeframes": counted,
    }


def _bucket_dir(score: float, weight: float) -> str:
    if not weight:
        return "neutral"
    norm = score / weight
    if norm > 0.15:
        return "bullish"
    if norm < -0.15:
        return "bearish"
    return "neutral"
