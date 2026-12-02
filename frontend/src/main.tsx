import { DualMarket } from "./DualMarket";
import { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { Observations, ForkHistory, RetailTestnetSettlement, TestnetSettlement } from "./Reports";
import { Trade } from "./Trade";
import { Analytics, Simulation, Tag, type Evidence } from "./evidence";
import { useWallet, message } from "./wallet";
import { settlementChain } from "./network";
import { BackendView } from "./backend";
import "./style.css";
const tabs = [
  "Trade",
  "Orderbook",
  "Agent Activity",
  "Execution History",
  "Analytics & Verification",
  "Order Entry",
] as const;
type Page = (typeof tabs)[number];
const titles: Record<Page, string> = {
  Trade: "Trading workspace",
  Orderbook: "Order book",
  "Agent Activity": "Agent activity",
  "Execution History": "Execution history",
  "Analytics & Verification": "Market verification",
  "Order Entry": "Order entry",
};
function activePage(): Page {
  return (
    tabs.find(
      (t) =>
        encodeURIComponent(t) === location.hash.slice(1) ||
        (t === "Order Entry" && location.hash === "#Demo%20Mode"),
    ) || "Trade"
  );
}
function App() {
  const [page, setPage] = useState<Page>(activePage),
    [data, setData] = useState<Evidence | null>(null),
    [error, setError] = useState("");
  const wallet = useWallet();
  const [engineMode, setEngineMode] = useState("UNVERIFIED");
  useEffect(() => {
    const abort = new AbortController();
    fetch("/engine/agent/status", { signal: abort.signal })
      .then((r) => r.json())
      .then((v) =>
        setEngineMode(
          v.mode === "FORK"
            ? "HSK fork"
            : v.mode === "MOCK"
              ? "Local order book"
              : "UNVERIFIED",
        ),
      )
      .catch(() => {});
    return () => abort.abort();
  }, [page]);
  const marketPage = page === "Trade" || page === "Analytics & Verification";

  useEffect(() => {
    const fn = () => setPage(activePage());
    window.addEventListener("hashchange", fn);
    return () => window.removeEventListener("hashchange", fn);
  }, []);
  useEffect(() => {
    const abort = new AbortController();
    fetch("/evidence/replay.json", { signal: abort.signal })
      .then((r) => {
        if (!r.ok) throw Error("Archived replay unavailable.");
        return r.json();
      })
      .then((d) => {
        if (d.version !== "agent-d-replay/1")
          throw Error("Replay version mismatch.");
        setData(d);
      })
      .catch((e) => {
        if (!abort.signal.aborted) setError(message(e));
      });
    return () => abort.abort();
  }, []);
  return (
    <>
      <header>
        <div className="brand">
          <b className="logo">H</b>
          <span>
            HSK <strong>Smart Execution</strong>
          </span>
        </div>
        {settlementChain === 133 && (
          <span data-testid="settlement-chain">
            Settlement: HashKey Testnet <b>133</b>
          </span>
        )}
        <button onClick={wallet.toggle}>
          {wallet.account
            ? wallet.account.slice(0, 6) +
              "…" +
              wallet.account.slice(-4) +
              " · Disconnect"
            : "Connect wallet"}
        </button>
      </header>
      <div className="shell">
        <aside>
          <small>WORKSPACE</small>
          <nav>
            {tabs.map((t, i) => (
              <a
                key={t}
                href={"#" + encodeURIComponent(t)}
                aria-current={t === page ? "page" : undefined}
              >
                <span aria-hidden>{["⇄", "▤", "⌁", "◷", "▥", "▷"][i]}</span>
                {t}
              </a>
            ))}
          </nav>
          <div className="network">
            <i /> {marketPage ? "HashKey Chain" : "Local engine"}{" "}
            <b>{marketPage ? "177" : "31337"}</b>
          </div>

        </aside>
        <main>
          <div className="page-head">
            <div>
              <h1>{titles[page]}</h1>
            </div>
            <Tag>
              {page === "Analytics & Verification"
                ? "Observations and backtests"
                : page === "Trade"
                  ? "MAINNET · READ_ONLY"
                  : engineMode}
            </Tag>
          </div>
          {wallet.error && (
            <p className="error" role="alert">
              {wallet.error}
            </p>
          )}
          {wallet.account && (
            <section className="wallet">
              <code>{wallet.account}</code>
              <span>Chain {wallet.chain}</span>
              {wallet.chain !== 177 && page === "Trade" ? (
                <button onClick={() => wallet.switchChain(177)}>
                  Switch to HashKey Chain
                </button>
              ) : wallet.chain === 177 || (wallet.chain === 133 && settlementChain === 133) ? (
                <span>
                  {wallet.chain === 133 ? "Testnet HSK / WHSK / tUSDT" : "HSK / WHSK / USDT"} ·{" "}
                  {wallet.holdings.length
                    ? wallet.holdings.join(" / ")
                    : "Balances pending or unavailable"}
                </span>
              ) : null}
              {settlementChain === 133 && page !== "Trade" && wallet.chain !== 133 && (
                <button onClick={() => wallet.switchChain(133)}>
                  Switch to HashKey Testnet
                </button>
              )}
            </section>
          )}
          {page === "Trade" ? (
            <>
              <Trade />
              <Observations />
            </>
          ) : page === "Analytics & Verification" ? (
            <>
              <Observations />
              {data && (
                <>
                  <Analytics data={data} />
                  <Simulation data={data} />
                </>
              )}
            </>
          ) : page === "Order Entry" ? (
            <>
              <BackendView
                section="Local Order"
                account={wallet.account}
                chain={wallet.chain}
              />
            </>
          ) : (
            <>
              <BackendView
                key={page}
                section={page}
                account={wallet.account}
                chain={wallet.chain}
              />
              {page === "Execution History" && (
                <>
                  <ForkHistory />
                  <RetailTestnetSettlement />
                  <TestnetSettlement />
                </>
              )}
            </>
          )}
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
        </main>
      </div>
    </>
  );
}
function EntryPoint() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const update = () => setHash(location.hash);
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return hash &&
    (hash === "#Demo%20Mode" ||
      tabs.some((t) => "#" + encodeURIComponent(t) === hash)) ? (
    <>
      <a href="#" className="return-market">
        HSK Dual-Market
      </a>
      <App />
    </>
  ) : (
    <DualMarket />
  );
}
createRoot(document.getElementById("root")!).render(<EntryPoint />);
