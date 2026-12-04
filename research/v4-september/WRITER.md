# What did the ordinary LP earn?

The ordinary LP starts each listing with one WETH and deposits the same liquidity as the writer. Minted principal rounds up, withdrawn principal rounds down, and unspent opening wei stay in both portfolios. Both exit at the same price. For a cap we use the first post-bid swap that crossed the lower tick, including its fees. The archive records that swap’s block hash, transaction hash, pool-event index and log index. Later transactions in the same block can move the price again. For a lapse or a void, the ordinary position stays until the original end block. [28 matched exits and raw token bounds](writer.json.gz)

The fee bounds hold the historical swaps, donations and price path fixed and add the synthetic lot to the liquidity sharing the fees. A different order flow after entry could produce different fees. We reconstruct active liquidity from the pool’s authenticated position history and match it against the liquidity emitted by each of the 14,609 swaps up to the matched exits. We process every swap in chain order. A block that starts and ends outside the position can contain fee-earning swaps in between. Of the checked swaps, 1,131 stayed inside the position and 78 touched a boundary. The window contained zero donations. The replay credits a donation only when the position covers the current tick. [Position history](../rangecall-existing-ranges/README.md) · [Replay](writer.py)

For a swap step with gross input `g`, v4 charges `ceil(g × swapFee / 1,000,000)` and sends `floor(g × protocolFee / 1,000,000)` to the protocol. The pool’s fixed 500-pip LP fee and emitted total fee identify the protocol rate. We allow outward rounding once per possible step, then bound fee growth with the smallest and largest active liquidity inside the traded interval, including the synthetic lot. For a swap that crosses a boundary the lower bound credits zero and the upper bound credits the whole swap’s possible LP fee. The final collection uses the contract’s Q128 rounding. Fifteen dates have zero fees at both bounds.

The intervals establish the same worst-fifth dates for the ordinary LP and the writers at 10 and 20 bps. In the first half, September 13 and 15 have full tail mass and September 10 has the fractional remainder. In the second half October 2 and 7 have full mass and October 6 has the remainder. Across all 28 dates September 10, 13, 15 and October 2 and 7 have full mass, followed by September 22 at the boundary. Removing the void date changes the fractional weights and keeps these dates. The smallest gap between upper and lower returns across those weight boundaries exceeds 40.42, 19.25 and 13.54 basis points of opening capital, respectively.

As a control, the same code reproduces all 28 October exit prices and ordered cap references. Its 56 fee intervals, one per currency per date, all intersect the previously published bounds based on StateView fee growth. [October method and measurements](../v4-october/writer/README.md)

```sh
python3 research/v4-september/writer.py --cache /tmp/uhi-sep-market \
  --history-cache /tmp/uhi-position-history > /tmp/uhi-sep-writer.json
python3 research/v4-september/writer.py --market research/v4-october/market.json.gz \
  --cache /tmp/uhi-oct-market --history-cache /tmp/uhi-position-history \
  --check-october > /tmp/uhi-oct-writer-control.json
```
