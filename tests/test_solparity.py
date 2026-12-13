"""Unit and HTTP tests for SolParity."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

from solparity.analytics import analyze_market_hours_drift, compute_parity_metrics, generate_media_brief
from solparity.app import SolParityApp, make_handler
from solparity.config import Settings


class _FakeCG:
    def get_token_and_pools(self, mint: str):
        return {
            "mint": mint,
            "symbol": "TSLAx",
            "name": "Tesla xStock",
            "price_usd": 352.50,
            "volume_24h_usd": 2_800_000.0,
            "issuer": "Backed xStocks",
            "underlying_ticker": "TSLA",
            "pools": [
                {"address": "Pool111111111111111111111111111111111111111", "name": "TSLAx / USDC", "dex": "raydium", "price_usd": 352.50, "tvl_usd": 1_200_000.0, "volume_24h_usd": 2_000_000.0, "turnover_24h": 1.67},
                {"address": "Pool222222222222222222222222222222222222222", "name": "TSLAx / SOL", "dex": "orca", "price_usd": 353.80, "tvl_usd": 400_000.0, "volume_24h_usd": 800_000.0, "turnover_24h": 2.0},
            ],
        }

    def get_pool_hourly_ohlcv(self, pool_address: str, limit: int = 120):
        base_ts = 1765152000
        return [
            {"ts": base_ts + i * 3600, "open": 350.0, "high": 353.0, "low": 349.0, "close": 350.5 + (i % 5) * 0.4, "volume_usd": 50_000.0 + (i % 3) * 10_000.0}
            for i in range(48)
        ]

    def get_best_hourly_ohlcv(self, pools, limit: int = 120):
        return self.get_pool_hourly_ohlcv(pools[0]["address"], limit=limit), "TSLAx / USDC (raydium)"

    def estimate_swap_friction_bps(self, mint: str, trade_usd: float = 5000.0) -> float:
        return 25.0


class _FakeTradFi:
    def get_reference_quote(self, ticker, fallback_price=0.0):
        return {
            "ticker": ticker or "TSLA",
            "reference_price_usd": 350.00,
            "previous_close_usd": 349.00,
            "source": "Wall Street Spot (TSLA)",
            "us_market_session": "US Market Closed (Solana 24/7 Discovery)",
            "us_market_open": False,
        }


class _FakeRPC:
    def inspect_mint(self, mint: str, is_rwa: bool = True):
        return {
            "verified": True,
            "program": "spl-token-2022",
            "mint_authority_active": True,
            "freeze_authority_active": True,
            "extensions": ["permanentDelegate", "metadataPointer"],
            "ui_supply": 50000.0,
            "compliance_note": "Regulated RWA issuer structure.",
        }


class SolParityTests(unittest.TestCase):
    def test_parity_arb_and_drift_math(self) -> None:
        cg = _FakeCG()
        tok = cg.get_token_and_pools("XsDoVfqeBukxuZHWhdvWHBhgEHjGNst4MLodqsJHzoB")
        ref = _FakeTradFi().get_reference_quote("TSLA")
        parity = compute_parity_metrics(tok, ref, friction_bps=25.0)
        self.assertAlmostEqual(parity["spread_bps"], 71.43, places=1)
        self.assertAlmostEqual(parity["net_arb_edge_bps"], 46.43, places=1)
        self.assertEqual(parity["arb_status"], "Arbitrageable")
        self.assertGreater(parity["cross_dex_spread_bps"], 30.0)
        self.assertGreater(parity["liquidity_quality_score"], 60.0)
        self.assertGreater(parity["liquidity_hhi"], 0)

        candles, src = cg.get_best_hourly_ohlcv(tok["pools"])
        self.assertEqual(src, "TSLAx / USDC (raydium)")
        drift = analyze_market_hours_drift(candles, 350.0)
        self.assertEqual(drift["candle_count"], 48)
        self.assertGreater(drift["off_hours_volume_share_pct"], 50.0)
        self.assertTrue(drift["ou_model"]["calibrated"])
        self.assertIsNotNone(drift["ou_model"]["half_life_hours"])

        media = generate_media_brief(tok, ref, parity, drift, _FakeRPC().inspect_mint(tok["mint"]))
        self.assertIn("TSLAx", media["markdown"])
        self.assertIn("@coingecko_api", media["x_thread"])

    def test_http_endpoints(self) -> None:
        settings = Settings("127.0.0.1", 0, "", "demo", "https://api.mainnet-beta.solana.com")
        app = SolParityApp(settings, cg=_FakeCG(), tradfi=_FakeTradFi(), rpc=_FakeRPC())
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as r:
                self.assertEqual(r.status, 200)
                h = json.loads(r.read())
                self.assertEqual(h["service"], "SolParity")
                self.assertEqual(len(h["catalog"]), 9)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview") as r:
                d = json.loads(r.read())
                self.assertEqual(len(d["assets"]), 9)
                self.assertGreaterEqual(len(d["sector_summary"]), 4)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/asset?mint=XsDoVfqeBukxuZHWhdvWHBhgEHjGNst4MLodqsJHzoB") as r:
                d = json.loads(r.read())
                self.assertIn("net_arb_edge_bps", d["parity"])
                self.assertEqual(d["drift"]["ohlcv_source_pool"], "TSLAx / USDC (raydium)")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
