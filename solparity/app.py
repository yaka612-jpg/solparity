"""HTTP router and application service for SolParity."""

from __future__ import annotations

import json
import mimetypes
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

from .analytics import analyze_market_hours_drift, compute_parity_metrics, generate_media_brief
from .config import BASE_DIR, Settings
from .market_data import (
    CATALOG_BY_MINT,
    RWA_CATALOG,
    CoinGeckoClient,
    DataSourceError,
    SolanaComplianceClient,
    TradFiReferenceClient,
    is_valid_solana_address,
)

STATIC_DIR = BASE_DIR / "static"


class SolParityApp:
    def __init__(
        self,
        settings: Settings,
        cg: CoinGeckoClient | None = None,
        tradfi: TradFiReferenceClient | None = None,
        rpc: SolanaComplianceClient | None = None,
    ) -> None:
        self.settings = settings
        self.cg = cg or CoinGeckoClient(settings)
        self.tradfi = tradfi or TradFiReferenceClient()
        self.rpc = rpc or SolanaComplianceClient(settings.solana_rpc_url)

    def _overview_row(self, item: dict[str, Any]) -> dict[str, Any]:
        mint = item["mint"]
        try:
            tok = self.cg.get_token_and_pools(mint)
            ref = self.tradfi.get_reference_quote(item.get("underlying_ticker"), tok["price_usd"])
            parity = compute_parity_metrics(tok, ref)
            return {
                "ok": True,
                "mint": mint,
                "symbol": tok["symbol"],
                "name": tok["name"],
                "category": item["category"],
                "asset_class": item.get("asset_class", item["category"]),
                "issuer": item["issuer"],
                "underlying_ticker": item.get("underlying_ticker") or "USD-YIELD",
                "onchain_price_usd": parity["onchain_price_usd"],
                "reference_price_usd": parity["reference_price_usd"],
                "spread_bps": parity["spread_bps"],
                "spread_pct": parity["spread_pct"],
                "verdict": parity["verdict"],
                "dex_friction_bps": parity["dex_friction_bps"],
                "net_arb_edge_bps": parity["net_arb_edge_bps"],
                "arb_status": parity["arb_status"],
                "volume_24h_usd": parity["volume_24h_usd"],
                "total_pool_tvl_usd": parity["total_pool_tvl_usd"],
                "cross_dex_spread_bps": parity["cross_dex_spread_bps"],
                "liquidity_quality_score": parity["liquidity_quality_score"],
                "us_market_session": ref["us_market_session"],
            }
        except Exception as exc:
            return {
                "ok": False,
                "mint": mint,
                "symbol": item["symbol"],
                "name": item["name"],
                "category": item["category"],
                "issuer": item["issuer"],
                "error": str(exc),
            }

    def handle_overview(self) -> tuple[int, dict[str, Any]]:
        with ThreadPoolExecutor(max_workers=3) as pool:
            rows = list(pool.map(self._overview_row, RWA_CATALOG))
        ok_rows = [r for r in rows if r.get("ok")]
        total_vol = round(sum(r["volume_24h_usd"] for r in ok_rows), 2)
        total_tvl = round(sum(r["total_pool_tvl_usd"] for r in ok_rows), 2)
        avg_abs_spread = (
            round(sum(abs(r["spread_bps"]) for r in ok_rows) / len(ok_rows), 2) if ok_rows else 0.0
        )
        widest = max(ok_rows, key=lambda r: abs(r["spread_bps"])) if ok_rows else None
        sectors: dict[str, list[dict[str, Any]]] = {}
        for r in ok_rows:
            ac = r.get("asset_class") or r.get("category") or "RWA"
            sectors.setdefault(ac, []).append(r)
        sector_summary = [
            {
                "asset_class": ac,
                "count": len(items),
                "volume_24h_usd": round(sum(x["volume_24h_usd"] for x in items), 2),
                "tvl_usd": round(sum(x["total_pool_tvl_usd"] for x in items), 2),
                "avg_abs_spread_bps": round(sum(abs(x["spread_bps"]) for x in items) / len(items), 2),
            }
            for ac, items in sectors.items()
        ]
        return 200, {
            "assets": rows,
            "sector_summary": sector_summary,
            "summary": {
                "tracked_assets": len(RWA_CATALOG),
                "total_24h_volume_usd": total_vol,
                "total_pool_tvl_usd": total_tvl,
                "avg_abs_spread_bps": avg_abs_spread,
                "widest_dislocation": widest,
            },
            "attribution": {
                "coingecko": "https://www.coingecko.com/en/api/?utm_source=solparity&utm_medium=referral",
                "geckoterminal": "https://www.geckoterminal.com/?utm_source=solparity&utm_medium=referral",
            },
        }

    def handle_asset(self, mint: str, hours: int = 120) -> tuple[int, dict[str, Any]]:
        if not is_valid_solana_address(mint):
            return 400, {"error": "Invalid Solana mint address."}
        try:
            tok = self.cg.get_token_and_pools(mint)
        except DataSourceError as exc:
            return 502, {"error": str(exc)}

        is_rwa = mint in CATALOG_BY_MINT
        ref = self.tradfi.get_reference_quote(tok.get("underlying_ticker"), tok["price_usd"])
        friction_bps = (
            self.cg.estimate_swap_friction_bps(mint)
            if hasattr(self.cg, "estimate_swap_friction_bps")
            else 25.0
        )
        parity = compute_parity_metrics(tok, ref, friction_bps=friction_bps)
        rpc_xray = self.rpc.inspect_mint(mint, is_rwa=is_rwa)

        candles: list[dict[str, Any]] = []
        ohlcv_pool_label = ""
        if tok["pools"]:
            if hasattr(self.cg, "get_best_hourly_ohlcv"):
                candles, ohlcv_pool_label = self.cg.get_best_hourly_ohlcv(tok["pools"], limit=hours)
            else:
                try:
                    candles = self.cg.get_pool_hourly_ohlcv(tok["pools"][0]["address"], limit=hours)
                    ohlcv_pool_label = f"{tok['pools'][0].get('name', 'Pool')} ({tok['pools'][0].get('dex', 'solana')})"
                except DataSourceError:
                    candles = []

        drift = analyze_market_hours_drift(candles, ref["reference_price_usd"])
        drift["ohlcv_source_pool"] = ohlcv_pool_label
        media = generate_media_brief(tok, ref, parity, drift, rpc_xray)
        return 200, {
            "token": tok,
            "reference": ref,
            "parity": parity,
            "drift": drift,
            "rpc_xray": rpc_xray,
            "media": media,
            "attribution": {
                "coingecko": "https://www.coingecko.com/en/api/?utm_source=solparity&utm_medium=referral",
                "geckoterminal": "https://www.geckoterminal.com/?utm_source=solparity&utm_medium=referral",
            },
        }


def make_handler(app: SolParityApp):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_file(self, path: Path) -> None:
            if not path.exists() or not path.is_file():
                self._send_json(404, {"error": "File not found"})
                return
            mime, _ = mimetypes.guess_type(str(path))
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/":
                self._send_file(STATIC_DIR / "index.html")
                return
            if path == "/embed":
                self._send_file(STATIC_DIR / "embed.html")
                return
            if path.startswith("/static/"):
                rel = path[len("/static/") :]
                target = (STATIC_DIR / rel).resolve()
                if STATIC_DIR.resolve() not in target.parents and target != STATIC_DIR.resolve():
                    self._send_json(403, {"error": "Forbidden"})
                    return
                self._send_file(target)
                return
            if path == "/api/health":
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "service": "SolParity",
                        "coingecko_tier": app.settings.coingecko_api_tier,
                        "coingecko_key_configured": bool(app.settings.coingecko_api_key),
                        "catalog": RWA_CATALOG,
                    },
                )
                return
            if path == "/api/overview":
                code, payload = app.handle_overview()
                self._send_json(code, payload)
                return
            if path == "/api/asset":
                mint = (qs.get("mint") or [RWA_CATALOG[0]["mint"]])[0].strip()
                try:
                    hours = min(168, max(24, int((qs.get("hours") or ["120"])[0])))
                except ValueError:
                    hours = 120
                code, payload = app.handle_asset(mint, hours=hours)
                self._send_json(code, payload)
                return

            self._send_json(404, {"error": f"Unknown route: {path}"})

    return Handler
