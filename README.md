# SolParity — Solana 24/7 RWA & Tokenized Stock Parity + Media Studio

- **Demo Video (1080p Full-HD Walkthrough):** https://youtu.be/-mRI4Q4BOeo

> **Track real-time Solana DEX premiums & discounts on tokenized US stocks (xStocks) and RWAs vs Wall Street spot prices, quantify 24/7 off-hours liquidity drift, and export 1-click publication-ready Data Story Cards & embeddable widgets.**

Built from scratch for the **Long Tail: Analytics, Data & Media with CoinGecko Data** track (Superteam Earn × CoinGecko, Dec 2026).

---

## Original Insight
Tokenized equities (`TSLAx`, `NVDAx`, `AAPLx`, `GOOGLx`, `AMZNx`), index ETFs (`SPYx`, `QQQx`), tokenized gold (`GLDx`), and yield RWAs (`USDY`) trade **24/7 on Solana DEXs**, even while NASDAQ and NYSE are closed. SolParity tracks **9 live Solana RWAs across 4 asset classes** and answers three questions traditional dashboards ignore:
1. **Are you overpaying on-chain — and is it arbitrageable?** Live bps premium/discount of Solana DEX pools vs Wall Street spot, cross-DEX dispersion across Raydium/Orca/Meteora, and **Net Arbitrage Edge** after live `$5,000` Jupiter DEX execution friction.
2. **Does Solana actually discover prices when Wall Street sleeps — and how fast do dislocations close?** Uses multi-pool fallback CoinGecko hourly OHLCV to split **US Market Open Hours** vs **Off-Hours / Weekends**, calibrates an **Ornstein-Uhlenbeck (O-U) AR(1) Mean-Reversion Half-Life ($t_{1/2}$) & Spread Z-Score**, and computes **Cross-DEX Liquidity HHI** concentration.
3. **Is the story instantly shareable?** Generates 1200×675 PNG Data Story Cards, copy-paste X threads, and live `<iframe>` widgets on demand.

---

## How CoinGecko API is Used
`solparity/market_data.py` queries **CoinGecko Pro Onchain API** (`pro-api.coingecko.com/api/v3/onchain/...`, with automatic GeckoTerminal v2 fallback):
- `/networks/solana/tokens/{mint}?include=top_pools` — resolves live Solana DEX pool prices, TVL, 24h volume, and filters zero-volume decoy pools.
- `/networks/solana/pools/{pool}/ohlcv/hour` — feeds 120h–168h hourly candles into the US Open vs Off-Hours Drift engine.

Data provided by [CoinGecko API](https://www.coingecko.com/en/api/?utm_source=solparity&utm_medium=referral) · Powered by [GeckoTerminal](https://www.geckoterminal.com/?utm_source=solparity&utm_medium=referral).

## How Solana is Used
- Tracks live Solana Token-2022 tokenized equity mints (`TSLAx`, `NVDAx`, `SPYx`, `AAPLx`) and Ondo `USDY`.
- Runs direct Solana Mainnet RPC `getAccountInfo` (`jsonParsed`) inspection to surface Token-2022 issuer compliance extensions (`permanentDelegate`, `transferFeeConfig`, mint/freeze structure).

## Quickstart
```bash
cd solparity
cp .env.example .env
python3 server.py
# Open http://127.0.0.1:8789
```

### Run Tests
```bash
python3 -m unittest discover -s tests -v
```

---

## Screenshots

### 1. Live Solana RWA & Tokenized Stock Parity Board
![SolParity Live Parity Board](docs/screenshots/tab1_board.png)

### 2. US Open vs 24/7 Off-Hours Drift & Cross-DEX Pool Dispersion
![SolParity Off-Hours Drift and Cross-DEX Pools](docs/screenshots/tab2_drift.png)

### 3. 1-Click 1200×675 Data Story Card & Embeddable Media Studio
![SolParity Media Studio](docs/screenshots/tab3_media.png)
