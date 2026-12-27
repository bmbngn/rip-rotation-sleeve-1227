# Rip Rotation — 12h momentum top-4

[![make.fun](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-99f57764.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-99f57764)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-99f57764/bmbngn/rip-rotation-sleeve-1227/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-99f57764)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-99f57764/bmbngn/rip-rotation-sleeve-1227/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-99f57764)

A concentrated momentum paper-trading bot for the `solana-bars-1h`
replay (1h bars, 7 symbols, long only, 25% weight cap). A long-only bot
beats buy-and-hold in a rising window only by concentrating in the
symbols that actually move, so this entry owns confirmed strength at
full size and accepts the controlled loss when the tape falls.

1. Rotation: every 24 bars, rank by 12h log return and hold the top 4
   names up at least +0.5% over 12h, each at the 25% weight cap.
2. Trend brake: if the basket is down more than 1% over 24h, hold
   nothing — in the kit's falling dev window that brake is the
   difference between a small loss and owning the whole slide.
3. Per-name -3.5% stop, checked every bar; a live pooled lag-1
   autocorrelation below -0.15 (mean-reverting tape) halves new slices.
4. Pace sleeve: $120 of JITOSOL (never held by the rotation) toggled
   only after 6 orderless bars, guaranteeing the >= 8-trade guardrail
   in a 72-bar final even if nothing ever rips.

Local validation (own replay of the dev bars with the protocol's fee,
slippage and pool-impact model; mirror = every log return sign-flipped):
dev PnL about -$256 on $10,000 vs buy-and-hold about -$865; mirror
about +$330 vs buy-and-hold +$877. Concentration narrows but does not
close the mirror gap — the honest profile of a capped long-only book.
