"""Original analytics & media generation engine for SolParity."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from .market_data import TradFiReferenceClient


def compute_parity_metrics(token: dict[str, Any], ref: dict[str, Any], friction_bps: float = 25.0) -> dict[str, Any]:
    """Compare on-chain Solana DEX prices against Wall Street / benchmark reference price."""
    ref_price = float(ref.get("reference_price_usd") or 0.0)
    onchain_price = float(token.get("price_usd") or 0.0)
    if ref_price > 0 and onchain_price > 0:
        spread_pct = ((onchain_price - ref_price) / ref_price) * 100.0
        spread_bps = spread_pct * 100.0
    else:
        spread_pct = 0.0
        spread_bps = 0.0

    pool_rows: list[dict[str, Any]] = []
    for pool in token.get("pools", []):
        pp = float(pool.get("price_usd") or onchain_price)
        p_bps = ((pp - ref_price) / ref_price) * 10000.0 if (ref_price > 0 and pp > 0) else 0.0
        pool_rows.append(
            {
                **pool,
                "parity_bps": round(p_bps, 2),
                "parity_pct": round(p_bps / 100.0, 4),
                "status": (
                    "Tight Parity"
                    if abs(p_bps) <= 25.0
                    else ("Onchain Premium" if p_bps > 0 else "Onchain Discount")
                ),
            }
        )

    tightest = min(pool_rows, key=lambda r: abs(r["parity_bps"])) if pool_rows else None
    widest = max(pool_rows, key=lambda r: abs(r["parity_bps"])) if pool_rows else None
    cross_dex_spread_bps = (
        round(
            max(r["parity_bps"] for r in pool_rows) - min(r["parity_bps"] for r in pool_rows),
            2,
        )
        if len(pool_rows) >= 2
        else 0.0
    )

    total_tvl = sum(r["tvl_usd"] for r in pool_rows)
    total_vol = float(token.get("volume_24h_usd") or sum(r["volume_24h_usd"] for r in pool_rows))
    tvl_score = min(45.0, math.log10(max(1.0, total_tvl)) * 7.5) if total_tvl > 0 else 0.0
    vol_score = min(35.0, math.log10(max(1.0, total_vol)) * 5.2) if total_vol > 0 else 0.0
    parity_score = max(0.0, 20.0 - min(20.0, abs(spread_bps) / 10.0))
    liquidity_quality_score = round(min(100.0, tvl_score + vol_score + parity_score), 1)

    if abs(spread_bps) <= 15.0:
        verdict = "Fair Parity"
    elif spread_bps > 75.0:
        verdict = "Elevated On-Chain Premium"
    elif spread_bps > 15.0:
        verdict = "Mild On-Chain Premium"
    elif spread_bps < -75.0:
        verdict = "Deep On-Chain Discount"
    else:
        verdict = "Mild On-Chain Discount"

    net_arb_edge_bps = round(max(0.0, abs(spread_bps) - float(friction_bps)), 2)
    if net_arb_edge_bps >= 20.0:
        arb_status = "Arbitrageable"
    elif net_arb_edge_bps > 0.0:
        arb_status = "Marginal Edge"
    else:
        arb_status = "Friction Band"

    return {
        "onchain_price_usd": round(onchain_price, 6),
        "reference_price_usd": round(ref_price, 6),
        "spread_bps": round(spread_bps, 2),
        "spread_pct": round(spread_pct, 4),
        "verdict": verdict,
        "dex_friction_bps": round(float(friction_bps), 1),
        "net_arb_edge_bps": net_arb_edge_bps,
        "arb_status": arb_status,
        "cross_dex_spread_bps": cross_dex_spread_bps,
        "tightest_pool": tightest,
        "widest_pool": widest,
        "total_pool_tvl_usd": round(total_tvl, 2),
        "volume_24h_usd": round(total_vol, 2),
        "liquidity_quality_score": liquidity_quality_score,
        "pools": pool_rows,
    }


def analyze_market_hours_drift(candles: list[dict[str, Any]], ref_price: float) -> dict[str, Any]:
    """Compare US Market Open hours vs Solana 24/7 Off-Hours & Weekend liquidity/volatility."""
    open_vols: list[float] = []
    off_vols: list[float] = []
    open_rets: list[float] = []
    off_rets: list[float] = []
    series: list[dict[str, Any]] = []

    prev_close: float | None = None
    for c in candles:
        dt = datetime.fromtimestamp(c["ts"], tz=timezone.utc)
        is_open = TradFiReferenceClient.is_us_market_open_utc(dt)
        close = float(c["close"])
        vol = float(c["volume_usd"])
        ret_pct = ((close - prev_close) / prev_close * 100.0) if (prev_close and prev_close > 0) else 0.0
        prev_close = close

        if is_open:
            open_vols.append(vol)
            if abs(ret_pct) < 50.0:
                open_rets.append(ret_pct)
        else:
            off_vols.append(vol)
            if abs(ret_pct) < 50.0:
                off_rets.append(ret_pct)

        parity_bps = ((close - ref_price) / ref_price * 10000.0) if (ref_price > 0 and close > 0) else 0.0
        series.append(
            {
                "ts": c["ts"],
                "label": dt.strftime("%b %d %H:00"),
                "close": round(close, 6),
                "volume_usd": round(vol, 2),
                "is_us_open": is_open,
                "parity_bps": round(parity_bps, 2),
            }
        )

    def _std(vals: list[float]) -> float:
        if len(vals) < 2:
            return 0.0
        mean = sum(vals) / len(vals)
        var = sum((x - mean) ** 2 for x in vals) / (len(vals) - 1)
        return math.sqrt(max(0.0, var))

    total_vol = sum(open_vols) + sum(off_vols)
    off_hours_vol_share_pct = round((sum(off_vols) / total_vol) * 100.0, 1) if total_vol > 0 else 0.0
    avg_open_vol = round(sum(open_vols) / len(open_vols), 2) if open_vols else 0.0
    avg_off_vol = round(sum(off_vols) / len(off_vols), 2) if off_vols else 0.0
    open_vol_std = round(_std(open_rets), 3)
    off_vol_std = round(_std(off_rets), 3)
    vol_ratio = round(off_vol_std / open_vol_std, 2) if open_vol_std > 0 else 1.0

    max_dev_bps = max((abs(p["parity_bps"]) for p in series), default=0.0)

    return {
        "candle_count": len(series),
        "us_open_candles": len(open_vols),
        "off_hours_candles": len(off_vols),
        "off_hours_volume_share_pct": off_hours_vol_share_pct,
        "avg_hourly_vol_us_open_usd": avg_open_vol,
        "avg_hourly_vol_off_hours_usd": avg_off_vol,
        "hourly_volatility_us_open_pct": open_vol_std,
        "hourly_volatility_off_hours_pct": off_vol_std,
        "off_hours_volatility_ratio": vol_ratio,
        "max_abs_deviation_bps": round(max_dev_bps, 2),
        "series": series[-96:],
    }


def generate_media_brief(
    token: dict[str, Any],
    ref: dict[str, Any],
    parity: dict[str, Any],
    drift: dict[str, Any],
    rpc: dict[str, Any],
) -> dict[str, str]:
    """Generate shareable data-journalism Markdown report and X thread draft."""
    sym = token["symbol"]
    sign = "+" if parity["spread_bps"] >= 0 else ""
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    tightest = parity.get("tightest_pool")
    tightest_txt = (
        f"{tightest['name']} ({tightest['dex']}, {tightest['parity_bps']:+.1f} bps)"
        if tightest
        else "Primary Solana DEX Pool"
    )

    markdown = f"""# SolParity Data Brief: {sym} ({token['name']})
*Generated {now_str} · Data via CoinGecko Onchain API & Solana Mainnet RPC*

## Key Parity Snapshot
- **Solana DEX Price:** `${parity['onchain_price_usd']:,.4f}`
- **Reference Price ({ref['source']}):** `${parity['reference_price_usd']:,.4f}`
- **On-Chain Parity Spread:** **{sign}{parity['spread_bps']:.1f} bps ({sign}{parity['spread_pct']:.2f}%)** — *{parity['verdict']}*
- **24h On-Chain Volume / Pool TVL:** `${parity['volume_24h_usd']:,.0f}` / `${parity['total_pool_tvl_usd']:,.0f}`
- **Tightest Parity Venue:** {tightest_txt}

## 24/7 Off-Hours vs US Market Hours Insight
- **{drift['off_hours_volume_share_pct']}%** of recent Solana DEX volume occurred while Wall Street was closed.
- Average hourly volume: `${drift['avg_hourly_vol_us_open_usd']:,.0f}` (US Open) vs `${drift['avg_hourly_vol_off_hours_usd']:,.0f}` (Off-Hours / Weekends).
- Hourly price volatility: `{drift['hourly_volatility_us_open_pct']}%` (US Open) vs `{drift['hourly_volatility_off_hours_pct']}%` (Off-Hours, `{drift['off_hours_volatility_ratio']}x` ratio).

## On-Chain Structure (Solana RPC)
- Program: `{rpc.get('program', 'unknown')}` | Extensions: `{', '.join(rpc.get('extensions') or []) or 'Standard SPL'}`
- Note: {rpc.get('compliance_note', '')}

*Data provided by CoinGecko API & GeckoTerminal.*
"""

    x_thread = (
        f"1/ Solana 24/7 RWA Parity Check — {sym} ({token['name']})\n\n"
        f"On-chain Solana DEX: ${parity['onchain_price_usd']:,.2f}\n"
        f"{ref['source']}: ${parity['reference_price_usd']:,.2f}\n"
        f"Spread: {sign}{parity['spread_bps']:.1f} bps ({parity['verdict']})\n\n"
        f"24h Solana DEX Vol: ${parity['volume_24h_usd']:,.0f} | Quality Score: {parity['liquidity_quality_score']}/100\n\n"
        f"2/ Does Solana actually trade stocks when Wall Street sleeps?\n"
        f"Over the last {drift['candle_count']}h of CoinGecko on-chain OHLCV:\n"
        f"• {drift['off_hours_volume_share_pct']}% of {sym} volume happened during US off-hours/weekends\n"
        f"• Tightest venue: {tightest_txt}\n"
        f"• Cross-DEX dispersion: {parity['cross_dex_spread_bps']:.1f} bps\n\n"
        f"3/ Live parity tracker + embeddable data cards powered by @coingecko_api & Solana RPC.\n"
        f"#Solana #RWA #TokenizedStocks #CoinGecko"
    )

    return {"markdown": markdown, "x_thread": x_thread}
