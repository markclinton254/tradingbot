"""Human-readable narrative generation for analysis reports."""

from __future__ import annotations

from typing import Any


def _fmt(value: Any, nd: int = 5) -> str:
    try:
        return f"{float(value):.{nd}f}"
    except (TypeError, ValueError):
        return str(value)


def timeframe_narrative(tf: str, analysis: dict[str, Any]) -> str:
    """Narrative for a single timeframe."""
    smc = analysis.get("smc", {})
    ict = analysis.get("ict", {})
    tech = analysis.get("technical", {})

    lines = [f"[{tf}] Structure is {smc.get('trend', 'ranging')}."]

    last_event = smc.get("last_event")
    if last_event:
        lines.append(
            f"Most recent structural shift: {last_event['kind']} "
            f"({last_event['direction']}) at {_fmt(last_event['price'])}."
        )

    pd_zone = smc.get("premium_discount") or {}
    if pd_zone:
        lines.append(
            f"Price is in the {pd_zone.get('zone')} of the dealing range "
            f"({_fmt(pd_zone.get('range_low'))}–{_fmt(pd_zone.get('range_high'))}, "
            f"equilibrium {_fmt(pd_zone.get('equilibrium'))})."
        )

    obs = smc.get("order_blocks") or []
    if obs:
        fresh = [o for o in obs if not o.get("mitigated")]
        lines.append(
            f"{len(obs)} order block(s) detected, {len(fresh)} unmitigated."
        )

    fvgs = smc.get("fair_value_gaps") or []
    if fvgs:
        open_fvgs = [g for g in fvgs if not g.get("filled")]
        lines.append(f"{len(open_fvgs)} open fair value gap(s) acting as draw on liquidity.")

    liq = smc.get("liquidity") or []
    if liq:
        lines.append(
            "Liquidity pools resting at: "
            + ", ".join(f"{le['kind']} ~{_fmt(le['price'])}" for le in liq[:3])
            + "."
        )

    sweeps = ict.get("liquidity_sweeps") or []
    if sweeps:
        lines.append(
            "Liquidity sweep(s): "
            + ", ".join(f"{s['direction']} @ {_fmt(s['level'])}" for s in sweeps[:3])
            + "."
        )

    disp = ict.get("displacement")
    if disp:
        lines.append(
            f"Displacement leg detected ({disp['direction']}, "
            f"{disp['magnitude_atr']:.2f}x ATR), indicating institutional intent."
        )

    if ict.get("killzone"):
        lines.append(f"Currently in the {ict['killzone']} killzone.")

    if tech:
        lines.append(
            f"Technicals: RSI {tech.get('rsi14', float('nan')):.1f}, "
            f"price {'above' if tech.get('close', 0) > tech.get('ema200', 0) else 'below'} "
            f"the 200 EMA, MACD histogram {tech.get('macd_hist', 0):+.5f}."
        )

    return " ".join(lines)


def build_narrative(
    symbol: str, per_tf: dict[str, dict[str, Any]], mtf: dict[str, Any]
) -> str:
    """Assemble the full multi-timeframe narrative report."""
    parts: list[str] = []
    parts.append(
        f"=== Multi-Timeframe Analysis: {symbol} ===\n"
        f"Overall HTF bias: {mtf['htf_bias'].upper()} "
        f"(score {mtf['score']:+.2f}, confidence {mtf['confidence']:.0%}). "
        f"Higher-timeframe direction is {mtf['htf_direction']}, lower-timeframe "
        f"direction is {mtf['ltf_direction']}. "
        f"{mtf['aligned_timeframes']}/{mtf['counted_timeframes']} timeframes "
        f"agree with the bias."
    )

    parts.append("\n--- Per-timeframe breakdown ---")
    for tf in per_tf:
        parts.append(timeframe_narrative(tf, per_tf[tf]))

    # Concluding synthesis.
    bias = mtf["htf_bias"]
    if bias == "neutral":
        conclusion = (
            "Synthesis: Conflicting signals across timeframes — no clean directional "
            "edge. Best to wait for higher-timeframe structure to resolve before "
            "committing risk."
        )
    else:
        opposite = "discount" if bias == "bullish" else "premium"
        conclusion = (
            f"Synthesis: With a {bias} higher-timeframe bias, the plan is to seek "
            f"{bias} entries from {opposite} pricing — ideally a lower-timeframe "
            f"change of character into an unmitigated order block or fair value gap, "
            f"after a liquidity sweep, targeting opposing liquidity."
        )
    parts.append("\n" + conclusion)

    return "\n".join(parts)
