"""Market data clients for SolParity: CoinGecko Onchain, Wall Street Reference & Solana RPC."""

from __future__ import annotations

import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

from .config import Settings

SOLANA_ADDR_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")

RWA_CATALOG: list[dict[str, Any]] = [
    {
        "symbol": "TSLAx",
        "name": "Tesla xStock",
        "mint": "XsDoVfqeBukxuZHWhdvWHBhgEHjGNst4MLodqsJHzoB",
        "underlying_ticker": "TSLA",
        "underlying_name": "Tesla Inc. (NASDAQ)",
        "category": "Tokenized Stock",
        "issuer": "Backed xStocks",
        "asset_class": "US Equity",
    },
    {
        "symbol": "NVDAx",
        "name": "NVIDIA xStock",
        "mint": "Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh",
        "underlying_ticker": "NVDA",
        "underlying_name": "NVIDIA Corp. (NASDAQ)",
        "category": "Tokenized Stock",
        "issuer": "Backed xStocks",
        "asset_class": "US Equity",
    },
    {
        "symbol": "SPYx",
        "name": "SP500 xStock",
        "mint": "XsoCS1TfEyfFhfvj8EtZ528L3CaKBDBRqRapnBbDF2W",
        "underlying_ticker": "SPY",
        "underlying_name": "SPDR S&P 500 ETF (NYSE)",
        "category": "Tokenized ETF",
        "issuer": "Backed xStocks",
        "asset_class": "US Index ETF",
    },
    {
        "symbol": "AAPLx",
        "name": "Apple xStock",
        "mint": "XsbEhLAtcf6HdfpFZ5xEMdqW8nfAvcsP5bdudRLJzJp",
        "underlying_ticker": "AAPL",
        "underlying_name": "Apple Inc. (NASDAQ)",
        "category": "Tokenized Stock",
        "issuer": "Backed xStocks",
        "asset_class": "US Equity",
    },
    {
        "symbol": "QQQx",
        "name": "Nasdaq xStock",
        "mint": "Xs8S1uUs1zvS2p7iwtsG3b6fkhpvmwz4GYU3gWAmWHZ",
        "underlying_ticker": "QQQ",
        "underlying_name": "Invesco QQQ Trust (NASDAQ)",
        "category": "Tokenized ETF",
        "issuer": "Backed xStocks",
        "asset_class": "US Index ETF",
    },
    {
        "symbol": "GOOGLx",
        "name": "Alphabet xStock",
        "mint": "XsCPL9dNWBMvFtTmwcCA5v3xWPSMEBCszbQdiLLq6aN",
        "underlying_ticker": "GOOGL",
        "underlying_name": "Alphabet Inc. (NASDAQ)",
        "category": "Tokenized Stock",
        "issuer": "Backed xStocks",
        "asset_class": "US Equity",
    },
    {
        "symbol": "AMZNx",
        "name": "Amazon.com xStock",
        "mint": "Xs3eBt7uRfJX8QUs4suhyU8p2M6DoUDrJyWBa8LLZsg",
        "underlying_ticker": "AMZN",
        "underlying_name": "Amazon.com Inc. (NASDAQ)",
        "category": "Tokenized Stock",
        "issuer": "Backed xStocks",
        "asset_class": "US Equity",
    },
    {
        "symbol": "GLDx",
        "name": "Gold xStock",
        "mint": "Xsv9hRk1z5ystj9MhnA7Lq4vjSsLwzL2nxrwmwtD3re",
        "underlying_ticker": "GLD",
        "underlying_name": "SPDR Gold Shares (NYSE)",
        "category": "Tokenized Commodity",
        "issuer": "Backed xStocks",
        "asset_class": "Precious Metal",
    },
    {
        "symbol": "USDY",
        "name": "Ondo US Dollar Yield",
        "mint": "A1KLoBrKBde8Ty9qtNQUtq3C2ortoC3u7twggz7sEto6",
        "underlying_ticker": None,
        "underlying_name": "US Treasury Yield Benchmark",
        "category": "Yield RWA",
        "issuer": "Ondo Finance",
        "asset_class": "Tokenized Treasury",
    },
]

CATALOG_BY_MINT = {item["mint"]: item for item in RWA_CATALOG}


def is_valid_solana_address(addr: str) -> bool:
    return bool(addr and SOLANA_ADDR_RE.match(addr.strip()))


def _ssl_context() -> ssl.SSLContext:
    for candidate in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
        if os.path.exists(candidate):
            return ssl.create_default_context(cafile=candidate)
    return ssl.create_default_context()


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or val == "":
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


class DataSourceError(RuntimeError):
    pass


class TTLCache:
    def __init__(self) -> None:
        self._store: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        item = self._store.get(key)
        if not item:
            return None
        expires_at, val = item
        if time.time() > expires_at:
            self._store.pop(key, None)
            return None
        return val

    def set(self, key: str, val: Any, ttl_sec: float) -> None:
        self._store[key] = (time.time() + ttl_sec, val)


def _pool_quality_key(pool: dict[str, Any]) -> tuple[int, float, float]:
    tvl = pool.get("tvl_usd", 0.0)
    vol = pool.get("volume_24h_usd", 0.0)
    # Filter out spam-TVL decoy pools with zero volume
    has_real_activity = 1 if (vol >= 500.0 and tvl >= 1000.0) else 0
    return (has_real_activity, vol, tvl)


class CoinGeckoClient:
    """CoinGecko Pro Onchain API client with automatic GeckoTerminal v2 fallback."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.cache = TTLCache()
        self.ctx = _ssl_context()

    def _request_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        qs = urllib.parse.urlencode(params or {})
        suffix = f"?{qs}" if qs else ""
        use_pro = bool(self.settings.coingecko_api_key) and self.settings.coingecko_api_tier == "pro"
        if use_pro:
            url = f"https://pro-api.coingecko.com/api/v3/onchain{path}{suffix}"
            headers = {
                "Accept": "application/json",
                "User-Agent": "SolParity/1.0",
                "x-cg-pro-api-key": self.settings.coingecko_api_key,
            }
        else:
            url = f"https://api.geckoterminal.com/api/v2{path}{suffix}"
            headers = {
                "Accept": "application/json;version=20230302",
                "User-Agent": "SolParity/1.0",
            }
            if self.settings.coingecko_api_key and self.settings.coingecko_api_tier == "demo":
                headers["x-cg-demo-api-key"] = self.settings.coingecko_api_key

        last_err: Exception | None = None
        for attempt in range(2):
            req = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=20, context=self.ctx) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                last_err = exc
                if exc.code == 429 and attempt == 0:
                    time.sleep(1.8)
                    continue
                raise DataSourceError(f"CoinGecko Onchain HTTP {exc.code}: {exc.reason}") from exc
            except Exception as exc:
                last_err = exc
                if attempt == 0:
                    time.sleep(0.8)
                    continue
                raise DataSourceError(f"CoinGecko Onchain network error: {exc}") from exc
        raise DataSourceError(f"CoinGecko request failed: {last_err}")

    def get_token_and_pools(self, mint: str) -> dict[str, Any]:
        cache_key = f"tok:{mint}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        raw_tok = self._request_json(f"/networks/solana/tokens/{mint}", {"include": "top_pools"})
        attrs = raw_tok.get("data", {}).get("attributes", {})
        included = raw_tok.get("included", [])

        pools: list[dict[str, Any]] = []
        for item in included:
            if item.get("type") != "pool":
                continue
            pa = item.get("attributes", {})
            dex_id = (
                item.get("relationships", {})
                .get("dex", {})
                .get("data", {})
                .get("id", "solana-dex")
            )
            base_id = (
                item.get("relationships", {})
                .get("base_token", {})
                .get("data", {})
                .get("id", "")
            )
            is_base = base_id.endswith(mint)
            pool_price = _safe_float(
                pa.get("base_token_price_usd") if is_base else pa.get("quote_token_price_usd"),
                _safe_float(attrs.get("price_usd")),
            )
            tvl = _safe_float(pa.get("reserve_in_usd"))
            vol24 = _safe_float(pa.get("volume_usd", {}).get("h24"))
            turnover = round(vol24 / tvl, 3) if tvl > 0 else 0.0
            pools.append(
                {
                    "address": pa.get("address", ""),
                    "name": pa.get("name", ""),
                    "dex": dex_id,
                    "price_usd": pool_price,
                    "tvl_usd": round(tvl, 2),
                    "volume_24h_usd": round(vol24, 2),
                    "turnover_24h": turnover,
                    "price_change_24h_pct": _safe_float(pa.get("price_change_percentage", {}).get("h24")),
                }
            )

        pools.sort(key=_pool_quality_key, reverse=True)
        meta = CATALOG_BY_MINT.get(mint, {})
        snap = {
            "mint": mint,
            "symbol": attrs.get("symbol") or meta.get("symbol") or mint[:6],
            "name": attrs.get("name") or meta.get("name") or "Solana Token",
            "price_usd": _safe_float(attrs.get("price_usd")),
            "fdv_usd": _safe_float(attrs.get("fdv_usd")),
            "market_cap_usd": _safe_float(attrs.get("market_cap_usd")),
            "volume_24h_usd": _safe_float(attrs.get("volume_usd", {}).get("h24")),
            "total_reserve_in_usd": _safe_float(attrs.get("total_reserve_in_usd")),
            "decimals": int(attrs.get("decimals") or 6),
            "category": meta.get("category", "Solana Onchain Asset"),
            "issuer": meta.get("issuer", "Onchain Token"),
            "underlying_ticker": meta.get("underlying_ticker"),
            "underlying_name": meta.get("underlying_name", "Global Spot Reference"),
            "pools": pools[:8],
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        self.cache.set(cache_key, snap, ttl_sec=120.0)
        return snap

    def get_pool_hourly_ohlcv(self, pool_address: str, limit: int = 168) -> list[dict[str, Any]]:
        cache_key = f"ohlcv:{pool_address}:{limit}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        raw = self._request_json(
            f"/networks/solana/pools/{pool_address}/ohlcv/hour",
            {"aggregate": 1, "limit": min(168, max(24, limit)), "currency": "usd"},
        )
        rows = raw.get("data", {}).get("attributes", {}).get("ohlcv_list", [])
        candles: list[dict[str, Any]] = []
        for row in rows:
            if len(row) < 6:
                continue
            candles.append(
                {
                    "ts": int(row[0]),
                    "open": _safe_float(row[1]),
                    "high": _safe_float(row[2]),
                    "low": _safe_float(row[3]),
                    "close": _safe_float(row[4]),
                    "volume_usd": _safe_float(row[5]),
                }
            )
        candles.sort(key=lambda c: c["ts"])
        self.cache.set(cache_key, candles, ttl_sec=300.0)
        return candles

    def get_best_hourly_ohlcv(self, pools: list[dict[str, Any]], limit: int = 120) -> tuple[list[dict[str, Any]], str]:
        """Try top 3 active Solana pools to guarantee complete hourly OHLCV candles."""
        best_candles: list[dict[str, Any]] = []
        best_label = ""
        for p in pools[:3]:
            addr = p.get("address", "")
            if not addr:
                continue
            try:
                candles = self.get_pool_hourly_ohlcv(addr, limit=limit)
            except DataSourceError:
                continue
            label = f"{p.get('name', 'Pool')} ({p.get('dex', 'solana')})"
            if len(candles) >= 12:
                return candles, label
            if len(candles) > len(best_candles):
                best_candles = candles
                best_label = label
        return best_candles, best_label

    def estimate_swap_friction_bps(self, mint: str, trade_usd: float = 5000.0) -> float:
        """Estimate one-way Solana DEX friction (Jupiter impact + baseline LP fee) in bps."""
        cache_key = f"fric:{mint}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return float(cached)
        usdc_mint = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
        url = "https://lite-api.jup.ag/swap/v1/quote?" + urllib.parse.urlencode(
            {"inputMint": usdc_mint, "outputMint": mint, "amount": str(int(trade_usd * 1e6)), "slippageBps": 100}
        )
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "SolParity/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=10, context=self.ctx) as resp:
                q = json.loads(resp.read().decode("utf-8"))
            impact_bps = abs(_safe_float(q.get("priceImpactPct"))) * 10000.0
            fric = round(max(8.0, min(500.0, impact_bps + 20.0)), 1)
            self.cache.set(cache_key, fric, ttl_sec=180.0)
            return fric
        except Exception:
            return 25.0


class TradFiReferenceClient:
    """Fetches Wall Street equity/ETF reference prices via Yahoo Finance public chart API."""

    def __init__(self) -> None:
        self.cache = TTLCache()
        self.ctx = _ssl_context()

    @staticmethod
    def is_us_market_open_utc(dt_utc: datetime) -> bool:
        # NYSE regular hours: Mon-Fri 13:30 - 20:00 UTC (approx EDT/EST blended window 13:30-21:00 UTC)
        if dt_utc.weekday() >= 5:
            return False
        minutes = dt_utc.hour * 60 + dt_utc.minute
        return (13 * 60 + 30) <= minutes <= (21 * 60)

    def get_reference_quote(self, ticker: str | None, fallback_price: float = 0.0) -> dict[str, Any]:
        now_utc = datetime.now(timezone.utc)
        us_open = self.is_us_market_open_utc(now_utc)
        if not ticker:
            return {
                "ticker": "BENCHMARK",
                "reference_price_usd": fallback_price,
                "previous_close_usd": fallback_price,
                "source": "CoinGecko Aggregated Spot",
                "us_market_session": "24/7 Onchain Yield" if fallback_price else "24/7 Crypto",
                "us_market_open": True,
                "fetched_at_utc": now_utc.isoformat(),
            }

        cache_key = f"ref:{ticker}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker)}?interval=1d&range=5d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=15, context=self.ctx) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            meta = data["chart"]["result"][0]["meta"]
            price = _safe_float(meta.get("regularMarketPrice"), fallback_price)
            prev = _safe_float(meta.get("chartPreviousClose"), price)
            out = {
                "ticker": ticker,
                "reference_price_usd": round(price, 4),
                "previous_close_usd": round(prev, 4),
                "source": f"Wall Street Spot ({ticker})",
                "us_market_session": "US Market Open" if us_open else "US Market Closed (Solana 24/7 Discovery)",
                "us_market_open": us_open,
                "fetched_at_utc": now_utc.isoformat(),
            }
            self.cache.set(cache_key, out, ttl_sec=120.0)
            return out
        except Exception:
            return {
                "ticker": ticker,
                "reference_price_usd": fallback_price,
                "previous_close_usd": fallback_price,
                "source": "Fallback Onchain Spot (TradFi feed unavailable)",
                "us_market_session": "US Market Open" if us_open else "US Market Closed",
                "us_market_open": us_open,
                "fetched_at_utc": now_utc.isoformat(),
            }


class SolanaComplianceClient:
    """Inspects Solana SPL / Token-2022 mint structure via Mainnet RPC for RWA transparency."""

    def __init__(self, rpc_url: str) -> None:
        self.rpc_url = rpc_url
        self.cache = TTLCache()
        self.ctx = _ssl_context()

    def inspect_mint(self, mint: str, is_rwa: bool = True) -> dict[str, Any]:
        cache_key = f"rpc:{mint}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached

        payload = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "getAccountInfo",
                "params": [mint, {"encoding": "jsonParsed"}],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            self.rpc_url,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "SolParity/1.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15, context=self.ctx) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            val = (res.get("result") or {}).get("value") or {}
            data = val.get("data") or {}
            program = data.get("program", "unknown")
            info = (data.get("parsed") or {}).get("info") or {}
            extensions = [ext.get("extension") for ext in (info.get("extensions") or []) if isinstance(ext, dict)]
            has_mint_auth = bool(info.get("mintAuthority"))
            has_freeze_auth = bool(info.get("freezeAuthority"))
            supply_raw = _safe_float(info.get("supply"))
            decimals = int(info.get("decimals") or 6)
            ui_supply = supply_raw / (10 ** decimals) if decimals >= 0 else supply_raw

            if is_rwa:
                compliance_note = (
                    "Regulated RWA / Tokenized Equity issuer structure: active mint/freeze or Token-2022 "
                    "extensions are standard for regulated issuance, redemption, and corporate-action compliance."
                    if (has_mint_auth or has_freeze_auth or program == "spl-token-2022")
                    else "Immutable SPL mint structure."
                )
            else:
                compliance_note = (
                    "Active mint/freeze authority detected — verify issuer trust before sizing."
                    if (has_mint_auth or has_freeze_auth)
                    else "Mint & freeze authorities revoked."
                )

            out = {
                "verified": True,
                "program": program,
                "mint_authority_active": has_mint_auth,
                "freeze_authority_active": has_freeze_auth,
                "extensions": extensions,
                "ui_supply": round(ui_supply, 2),
                "compliance_note": compliance_note,
            }
            self.cache.set(cache_key, out, ttl_sec=600.0)
            return out
        except Exception as exc:
            return {
                "verified": False,
                "program": "rpc-unavailable",
                "mint_authority_active": None,
                "freeze_authority_active": None,
                "extensions": [],
                "ui_supply": None,
                "compliance_note": f"Solana RPC inspection temporarily unavailable ({exc}).",
            }
