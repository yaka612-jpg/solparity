(() => {
  const $ = (id) => document.getElementById(id);
  let activeMint = null;
  let latestAssetData = null;
  let catalogAssets = [];
  let activeSector = "ALL";

  function switchTab(tabId) {
    document.querySelectorAll(".nav-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabId));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabId}`));
  }

  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  function renderAssetPills() {
    ["driftAssetPills", "mediaAssetPills"].forEach((cid) => {
      const wrap = $(cid);
      if (!wrap) return;
      wrap.innerHTML = "";
      catalogAssets.forEach((a) => {
        const btn = document.createElement("button");
        btn.className = "asset-pill" + (a.mint === activeMint ? " active" : "");
        btn.textContent = a.ok ? `${a.symbol} (${fmtBps(a.spread_bps)})` : a.symbol;
        btn.addEventListener("click", () => loadAsset(a.mint, false));
        wrap.appendChild(btn);
      });
    });
  }

  const fmtUsd = (v, dec = 2) => {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    if (Math.abs(n) >= 1e9) return `$${(n / 1e9).toFixed(2)}B`;
    if (Math.abs(n) >= 1e6) return `$${(n / 1e6).toFixed(2)}M`;
    if (Math.abs(n) >= 1e3 && dec === 0) return `$${Math.round(n).toLocaleString()}`;
    return `$${n.toLocaleString(undefined, { minimumFractionDigits: dec, maximumFractionDigits: dec })}`;
  };

  const fmtBps = (v) => {
    const n = Number(v || 0);
    return `${n >= 0 ? "+" : ""}${n.toFixed(1)} bps`;
  };

  const showError = (msg) => {
    const el = $("errorBanner");
    if (!msg) {
      el.classList.remove("show");
      el.textContent = "";
    } else {
      el.textContent = msg;
      el.classList.add("show");
    }
  };

  async function loadOverview() {
    showError("");
    try {
      const res = await fetch("/api/overview");
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to load overview");

      const sum = data.summary || {};
      $("sumVol").textContent = fmtUsd(sum.total_24h_volume_usd, 0);
      $("sumTvl").textContent = fmtUsd(sum.total_pool_tvl_usd, 0);
      $("sumSpread").textContent = `${Number(sum.avg_abs_spread_bps || 0).toFixed(1)} bps`;

      const assets = data.assets || [];
      catalogAssets = assets;
      const sectors = data.sector_summary || [];
      renderSectorPills(sectors, assets.length);
      renderOverviewRows();

      // Plain-English Market Takeaway Banner
      const okAssets = assets.filter((a) => a.ok && a.spread_bps !== undefined);
      const tb = $("humanTakeawayBox");
      if (tb && okAssets.length) {
        const top = okAssets.slice().sort((a, b) => Math.abs(b.spread_bps) - Math.abs(a.spread_bps))[0];
        const pct = Math.abs(Number(top.spread_bps) / 100).toFixed(2);
        const dir = top.spread_bps < 0 ? "cheaper" : "higher";
        tb.style.display = "block";
        tb.innerHTML = `<strong>💡 Live Market Takeaway:</strong> Right now <strong>${top.symbol}</strong> on Solana trades <strong>${pct}% ${dir}</strong> than Wall Street's <strong>$${Number(top.reference_price_usd).toFixed(2)}</strong> reference price. Click any row below to inspect its snap-back speed &amp; download a shareable card.`;
      }

      let firstOkMint = (assets.find((a) => a.ok) || {}).mint || null;
      renderAssetPills();
      if (!activeMint && firstOkMint) {
        await loadAsset(firstOkMint, false);
      } else if (activeMint) {
        highlightRow(activeMint);
      }
    } catch (err) {
      showError(err.message);
    }
  }

  function renderSectorPills(sectors, totalCount) {
    const wrap = $("sectorPills");
    if (!wrap) return;
    wrap.innerHTML = "";
    const allBtn = document.createElement("button");
    allBtn.className = "asset-pill" + (activeSector === "ALL" ? " active" : "");
    allBtn.textContent = `All (${totalCount})`;
    allBtn.addEventListener("click", () => {
      activeSector = "ALL";
      renderSectorPills(sectors, totalCount);
      renderOverviewRows();
    });
    wrap.appendChild(allBtn);

    sectors.forEach((s) => {
      const btn = document.createElement("button");
      btn.className = "asset-pill" + (activeSector === s.asset_class ? " active" : "");
      btn.textContent = `${s.asset_class} (${s.count})`;
      btn.addEventListener("click", () => {
        activeSector = s.asset_class;
        renderSectorPills(sectors, totalCount);
        renderOverviewRows();
      });
      wrap.appendChild(btn);
    });
  }

  function renderOverviewRows() {
    const tbody = $("overviewBody");
    tbody.innerHTML = "";
    const filtered = activeSector === "ALL"
      ? catalogAssets
      : catalogAssets.filter((a) => (a.asset_class || a.category) === activeSector);

    filtered.forEach((a) => {
      const tr = document.createElement("tr");
      tr.className = "clickable";
      tr.dataset.mint = a.mint;
      if (a.ok && a.us_market_session) {
        $("sessionBadge").textContent = a.us_market_session;
      }
      if (!a.ok) {
        tr.innerHTML = `
          <td><strong>${a.symbol}</strong><div style="font-size:11px;color:var(--muted)">${a.name}</div></td>
          <td colspan="7" style="color:var(--muted)">Temporarily unavailable (${a.error || "rate limit"})</td>
        `;
      } else {
        const pillCls = Math.abs(a.spread_bps) <= 15 ? "pill-pos" : (a.spread_bps > 0 ? "pill-warn" : "pill-neg");
        const arbCls = a.arb_status === "Arbitrageable" ? "pill-pos" : "pill-sky";
        const arbTxt = a.net_arb_edge_bps > 0 ? `+${Number(a.net_arb_edge_bps).toFixed(0)} bps` : "Friction Band";
        tr.innerHTML = `
          <td><strong>${a.symbol}</strong> <span class="pill pill-sky" style="margin-left:4px">${a.category}</span><div style="font-size:11px;color:var(--muted)">${a.name}</div></td>
          <td class="num">${fmtUsd(a.onchain_price_usd, 2)}</td>
          <td class="num">${fmtUsd(a.reference_price_usd, 2)} <span style="color:var(--muted);font-size:11px">${a.underlying_ticker}</span></td>
          <td class="num"><span class="pill ${pillCls}">${fmtBps(a.spread_bps)}</span></td>
          <td class="num"><span class="pill ${arbCls}">${arbTxt}</span></td>
          <td class="num">${fmtUsd(a.volume_24h_usd, 0)}</td>
          <td class="num">${fmtUsd(a.total_pool_tvl_usd, 0)}</td>
          <td class="num">${a.liquidity_quality_score}/100</td>
        `;
        tr.addEventListener("click", () => loadAsset(a.mint, true));
      }
      tbody.appendChild(tr);
    });
    if (activeMint) highlightRow(activeMint);
  }

  function highlightRow(mint) {
    document.querySelectorAll("#overviewBody tr").forEach((tr) => {
      tr.classList.toggle("active-row", tr.dataset.mint === mint);
    });
  }

  async function loadAsset(mint, openDriftTab = false) {
    activeMint = mint;
    highlightRow(mint);
    renderAssetPills();
    if (openDriftTab) switchTab("drift");
    showError("");
    try {
      const res = await fetch(`/api/asset?mint=${encodeURIComponent(mint)}&hours=120`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to load asset");
      latestAssetData = data;
      renderAsset(data);
    } catch (err) {
      showError(err.message);
    }
  }

  function renderAsset(data) {
    const { token, reference, parity, drift, rpc_xray, media } = data;
    const ou = drift.ou_model || {};
    const hlTxt = ou.half_life_hours ? `${ou.half_life_hours}h` : "Persistent";
    const zVal = Number(ou.z_score || 0);
    const zTxt = `${zVal >= 0 ? "+" : ""}${zVal.toFixed(2)}σ`;

    $("detailTitle").textContent = `${token.symbol} (${token.name}) — Parity & Off-Hours Drift`;
    const srcPool = drift.ohlcv_source_pool ? ` · OHLCV: ${drift.ohlcv_source_pool}` : "";
    $("detailSub").textContent = `${token.issuer} · Ref: ${reference.source} ($${Number(reference.reference_price_usd).toFixed(2)})${srcPool} · O-U Half-Life: ${hlTxt} · Z: ${zTxt} · HHI: ${parity.liquidity_hhi || 0}`;
    $("sessionBadge").textContent = reference.us_market_session;

    const vEl = $("detailVerdict");
    vEl.textContent = parity.verdict;
    vEl.className = "pill " + (Math.abs(parity.spread_bps) <= 15 ? "pill-pos" : (parity.spread_bps > 0 ? "pill-warn" : "pill-neg"));

    const dtb = $("driftTakeawayBox");
    if (dtb) {
      const pct = Math.abs(Number(parity.spread_bps || 0) / 100).toFixed(2);
      const dir = parity.spread_bps < 0 ? "cheaper than" : "higher than";
      dtb.style.display = "block";
      dtb.innerHTML = `<strong>💡 Plain-English Summary:</strong> <strong>${token.symbol}</strong> on Solana is currently <strong>${pct}% ${dir}</strong> Wall Street ($${Number(reference.reference_price_usd).toFixed(2)}). Historically, half of this price gap snaps back in <strong>~${hlTxt}</strong>, with <strong>${drift.off_hours_volume_share_pct}%</strong> of trading happening while US markets are closed.`;
    }

    $("kpiSpread").textContent = fmtBps(parity.spread_bps);
    $("kpiSpread").style.color = parity.spread_bps >= 0 ? "var(--amber)" : "var(--red)";
    $("kpiSpreadSub").textContent = `After-fee edge: +${Number(parity.net_arb_edge_bps || 0).toFixed(1)} bps`;

    $("kpiOffShare").textContent = `${drift.off_hours_volume_share_pct}%`;
    $("kpiOffShareSub").textContent = `${drift.off_hours_candles}h off-hours / ${drift.candle_count}h`;

    $("kpiOffVol").textContent = ou.half_life_hours ? `~${ou.half_life_hours} hrs` : "Persistent";
    $("kpiOffVolSub").textContent = `O-U Mean-Reversion Half-Life`;

    $("kpiCrossDex").textContent = `${parity.cross_dex_spread_bps.toFixed(1)} bps`;
    $("kpiCrossDexSub").textContent = `${(parity.pools || []).length} live Solana pools`;

    if ($("proQuantSummary")) {
      $("proQuantSummary").textContent =
        `Ornstein-Uhlenbeck AR(1) Half-Life: ${hlTxt} · Spread Z-Score: ${zTxt} · Liquidity HHI: ${parity.liquidity_hhi || 0} · Off-Hours Volatility: ${drift.hourly_volatility_off_hours_pct}% vs US Open ${drift.hourly_volatility_us_open_pct}% (${drift.off_hours_volatility_ratio}x).`;
    }

    renderDriftChart(drift.series || [], parity.reference_price_usd);
    renderPools(parity.pools || []);

    $("rpcProgramBadge").textContent = rpc_xray.program || "unknown";
    $("rpcNote").textContent = rpc_xray.compliance_note || "";
    const exts = (rpc_xray.extensions || []).join(", ") || "None (Standard SPL)";
    $("rpcMeta").textContent = `UI Supply: ${rpc_xray.ui_supply !== null ? Number(rpc_xray.ui_supply).toLocaleString() : "—"} · Extensions: ${exts}`;

    $("threadBox").textContent = media.x_thread || "";
    const embedUrl = `${window.location.origin}/embed?mint=${encodeURIComponent(token.mint)}`;
    $("openEmbedLink").href = embedUrl;
    $("embedBox").textContent = `<iframe src="${embedUrl}" width="460" height="260" style="border:0;border-radius:12px;overflow:hidden;" loading="lazy"></iframe>`;

    renderStoryCard(data);
  }

  function renderPools(pools) {
    const tbody = $("poolsBody");
    tbody.innerHTML = "";
    if (!pools.length) {
      tbody.innerHTML = `<tr><td colspan="5" style="color:var(--muted)">No active Solana pools found.</td></tr>`;
      return;
    }
    pools.forEach((p) => {
      const cls = Math.abs(p.parity_bps) <= 25 ? "pill-pos" : (p.parity_bps > 0 ? "pill-warn" : "pill-neg");
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><strong>${p.name}</strong> <span style="color:var(--muted);font-size:11px">(${p.dex})</span></td>
        <td class="num">${fmtUsd(p.price_usd, 3)}</td>
        <td class="num"><span class="pill ${cls}">${fmtBps(p.parity_bps)}</span></td>
        <td class="num">${fmtUsd(p.tvl_usd, 0)}</td>
        <td class="num">${fmtUsd(p.volume_24h_usd, 0)}</td>
      `;
      tbody.appendChild(tr);
    });
  }

  function renderDriftChart(series, refPrice) {
    const svg = $("driftSvg");
    if (!series.length) {
      svg.innerHTML = `<text x="360" y="110" fill="#94a3b8" text-anchor="middle" font-size="13">No hourly OHLCV candles available for this pool.</text>`;
      return;
    }
    const W = 720, H = 220, padL = 62, padR = 16, padT = 16, padB = 28;
    const prices = series.map((s) => s.close);
    if (refPrice > 0) prices.push(refPrice);
    let minP = Math.min(...prices);
    let maxP = Math.max(...prices);
    if (maxP - minP < 1e-9) { minP *= 0.99; maxP *= 1.01; }
    const padP = (maxP - minP) * 0.12;
    minP -= padP; maxP += padP;

    const xOf = (i) => padL + (i / Math.max(1, series.length - 1)) * (W - padL - padR);
    const yOf = (p) => padT + (1 - (p - minP) / (maxP - minP)) * (H - padT - padB);

    let out = "";
    // Off-hours shaded bands
    const barW = (W - padL - padR) / Math.max(1, series.length);
    series.forEach((pt, i) => {
      if (!pt.is_us_open) {
        out += `<rect x="${(xOf(i) - barW / 2).toFixed(1)}" y="${padT}" width="${(barW + 0.6).toFixed(1)}" height="${H - padT - padB}" fill="rgba(56,189,248,0.08)" />`;
      }
    });

    // Grid lines
    for (let g = 0; g <= 3; g++) {
      const val = minP + (g / 3) * (maxP - minP);
      const y = yOf(val);
      out += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="rgba(148,163,184,0.14)" stroke-dasharray="3,3" />`;
      out += `<text x="${padL - 8}" y="${(y + 4).toFixed(1)}" fill="#94a3b8" text-anchor="end" font-size="10" font-family="monospace">$${val.toFixed(2)}</text>`;
    }

    // Reference line
    if (refPrice > 0) {
      const ry = yOf(refPrice);
      out += `<line x1="${padL}" y1="${ry.toFixed(1)}" x2="${W - padR}" y2="${ry.toFixed(1)}" stroke="#38bdf8" stroke-width="1.5" stroke-dasharray="6,4" />`;
    }

    // Price polyline
    const pts = series.map((pt, i) => `${xOf(i).toFixed(1)},${yOf(pt.close).toFixed(1)}`).join(" ");
    out += `<polyline fill="none" stroke="#f59e0b" stroke-width="2.2" points="${pts}" />`;

    // X labels
    const idxs = [0, Math.floor(series.length / 2), series.length - 1];
    idxs.forEach((idx) => {
      out += `<text x="${xOf(idx).toFixed(1)}" y="${H - 8}" fill="#94a3b8" text-anchor="middle" font-size="10">${series[idx].label}</text>`;
    });

    svg.innerHTML = out;
  }

  function renderStoryCard(data) {
    const canvas = $("storyCanvas");
    const ctx = canvas.getContext("2d");
    const W = canvas.width, H = canvas.height;
    const { token, reference, parity, drift } = data;

    // Background gradient
    const bg = ctx.createLinearGradient(0, 0, W, H);
    bg.addColorStop(0, "#080d18");
    bg.addColorStop(1, "#132038");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    // Top accent rule
    ctx.fillStyle = "#f59e0b";
    ctx.fillRect(48, 42, 92, 5);

    ctx.fillStyle = "#94a3b8";
    ctx.font = "600 18px -apple-system, sans-serif";
    ctx.fillText("SOLPARITY  ·  SOLANA 24/7 RWA & TOKENIZED STOCK INTELLIGENCE", 48, 78);

    ctx.fillStyle = "#f8fafc";
    ctx.font = "700 48px Georgia, serif";
    ctx.fillText(`${token.symbol} (${token.name})`, 48, 138);

    // Big parity callout box
    ctx.fillStyle = "rgba(15, 23, 42, 0.9)";
    ctx.strokeStyle = "rgba(245, 158, 11, 0.45)";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.roundRect(48, 170, 520, 170, 16);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#94a3b8";
    ctx.font = "600 16px -apple-system, sans-serif";
    ctx.fillText("ON-CHAIN PARITY SPREAD VS WALL STREET", 74, 206);

    ctx.fillStyle = parity.spread_bps >= 0 ? "#f59e0b" : "#fb7185";
    ctx.font = "700 58px Menlo, monospace";
    ctx.fillText(fmtBps(parity.spread_bps), 74, 276);

    ctx.fillStyle = "#cbd5e1";
    ctx.font = "500 20px Menlo, monospace";
    ctx.fillText(`Solana DEX ${fmtUsd(parity.onchain_price_usd, 2)}  ·  Ref ${fmtUsd(parity.reference_price_usd, 2)}`, 74, 318);

    // Right stats card
    ctx.fillStyle = "rgba(15, 23, 42, 0.9)";
    ctx.strokeStyle = "rgba(56, 189, 248, 0.35)";
    ctx.beginPath();
    ctx.roundRect(600, 170, 552, 170, 16);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#38bdf8";
    ctx.font = "600 16px -apple-system, sans-serif";
    ctx.fillText("24/7 OFF-HOURS DISCOVERY INSIGHT", 626, 206);

    ctx.fillStyle = "#f8fafc";
    ctx.font = "700 44px Menlo, monospace";
    ctx.fillText(`${drift.off_hours_volume_share_pct}%`, 626, 266);

    ctx.fillStyle = "#cbd5e1";
    ctx.font = "500 18px -apple-system, sans-serif";
    ctx.fillText("of Solana DEX volume traded while Wall Street was closed", 626, 300);
    const ouCard = drift.ou_model || {};
    const hlCard = ouCard.half_life_hours ? `~${ouCard.half_life_hours}h` : "Persistent";
    ctx.fillStyle = "#94a3b8";
    ctx.font = "500 16px Menlo, monospace";
    ctx.fillText(`Snap-Back: ${hlCard}  ·  Net Arb: +${Number(parity.net_arb_edge_bps || 0).toFixed(0)} bps  ·  Quality: ${parity.liquidity_quality_score}/100`, 626, 326);

    // Mini sparkline chart box
    ctx.fillStyle = "rgba(8, 13, 24, 0.85)";
    ctx.strokeStyle = "rgba(148, 163, 184, 0.22)";
    ctx.beginPath();
    ctx.roundRect(48, 368, 1104, 224, 16);
    ctx.fill();
    ctx.stroke();

    const series = drift.series || [];
    if (series.length > 1) {
      const xs = 80, xe = 1120, ys = 398, ye = 562;
      const vals = series.map((s) => s.close);
      if (parity.reference_price_usd > 0) vals.push(parity.reference_price_usd);
      let lo = Math.min(...vals), hi = Math.max(...vals);
      if (hi - lo < 1e-9) { lo *= 0.99; hi *= 1.01; }
      const xOf = (i) => xs + (i / (series.length - 1)) * (xe - xs);
      const yOf = (v) => ys + (1 - (v - lo) / (hi - lo)) * (ye - ys);

      if (parity.reference_price_usd > 0) {
        const ry = yOf(parity.reference_price_usd);
        ctx.save();
        ctx.setLineDash([8, 6]);
        ctx.strokeStyle = "#38bdf8";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(xs, ry);
        ctx.lineTo(xe, ry);
        ctx.stroke();
        ctx.restore();
      }

      ctx.strokeStyle = "#f59e0b";
      ctx.lineWidth = 3.5;
      ctx.beginPath();
      series.forEach((s, i) => {
        const x = xOf(i), y = yOf(s.close);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      });
      ctx.stroke();
    }

    // Footer attribution
    ctx.fillStyle = "#94a3b8";
    ctx.font = "500 16px -apple-system, sans-serif";
    ctx.fillText("Data provided by CoinGecko API & GeckoTerminal  ·  Solana Mainnet RPC Verified", 48, 636);
    ctx.fillStyle = "#f59e0b";
    ctx.font = "600 16px Menlo, monospace";
    ctx.textAlign = "right";
    ctx.fillText(new Date().toISOString().slice(0, 16).replace("T", " ") + " UTC", 1152, 636);
    ctx.textAlign = "left";
  }

  $("refreshBtn").addEventListener("click", loadOverview);
  if ($("exportParityCsvBtn")) {
    $("exportParityCsvBtn").addEventListener("click", () => {
      const okRows = catalogAssets.filter((a) => a.ok);
      if (!okRows.length) return;
      const hdr = "symbol,name,category,solana_price_usd,wall_st_ref_usd,spread_bps,net_arb_edge_bps,volume_24h_usd,pool_tvl_usd,quality_score\n";
      const csv = hdr + okRows.map((a) =>
        `${a.symbol},"${a.name}",${a.category},${a.onchain_price_usd},${a.reference_price_usd},${a.spread_bps},${a.net_arb_edge_bps || 0},${a.volume_24h_usd},${a.total_pool_tvl_usd},${a.liquidity_quality_score}`
      ).join("\n");
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = "solparity_live_rwa_parity.csv";
      link.click();
    });
  }
  $("loadMintBtn").addEventListener("click", () => {
    const m = $("customMintInput").value.trim();
    if (m) loadAsset(m, true);
  });
  $("downloadPngBtn").addEventListener("click", () => {
    const canvas = $("storyCanvas");
    const a = document.createElement("a");
    const sym = latestAssetData?.token?.symbol || "solparity";
    a.download = `solparity_${sym.toLowerCase()}_card.png`;
    a.href = canvas.toDataURL("image/png");
    a.click();
  });
  $("copyThreadBtn").addEventListener("click", async () => {
    await navigator.clipboard.writeText($("threadBox").textContent);
    $("copyThreadBtn").textContent = "Copied!";
    setTimeout(() => { $("copyThreadBtn").textContent = "Copy Thread"; }, 1400);
  });
  $("copyEmbedBtn").addEventListener("click", async () => {
    await navigator.clipboard.writeText($("embedBox").textContent);
    $("copyEmbedBtn").textContent = "Copied <iframe>!";
    setTimeout(() => { $("copyEmbedBtn").textContent = "Copy Live Embed <iframe>"; }, 1400);
  });

  loadOverview();
})();
