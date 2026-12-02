# Screen structure

Back to the [README](../../README.md).

Names below are labels in the UI. The home page (`/`, "HSK Dual-Market") has a **Retail** and **Institutional** switch. Retail has "Order entry" (**Market** or **Limit**, side, quantity, "Execution settings", "Local wallet setup"), "Trade result" ("Execution Route" with DEX, direct and hybrid candidates, tx hash, balances) and the chat panel ("HashKey Chain pool", "Live order status", "Final order form conditions"). Institutional has an **Account** button with tabs **Orders** ("Settlement review", "Fill receipt") and **Funding**.

The workspace (`/#<tab>`, "HSK Smart Execution") has the tabs Trade, Orderbook, Agent Activity, **Execution History**, Analytics & Verification and Order Entry. Execution History holds "Fork settlement receipt", "Retail testnet settlement receipt" and "Testnet settlement receipt" (institutional). The header shows "Settlement: HashKey Testnet 133" when the app is built with `VITE_HSK_SETTLEMENT_CHAIN=133`. The two testnet receipt cards read static files in `frontend/public/evidence/`.
