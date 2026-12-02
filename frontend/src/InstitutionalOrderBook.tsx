import { useEffect, useState } from "react";
import { api } from "./engine";
import "./institutional-order-book.css";

type Level = { price: string; quantity: string };
type Snapshot = {
  asset: string;
  quoteCurrency: string;
  bids: Level[];
  asks: Level[];
};

const displayedLevels = 5;
const pollDelay = 1500;

function BookRows({ levels, side }: { levels: Level[]; side: "bid" | "ask" }) {
  if (!levels.length) {
    return (
      <tr>
        <td colSpan={3} className="book-message">
          No {side}s
        </td>
      </tr>
    );
  }

  return levels.slice(0, displayedLevels).map((level, index) => (
    <tr key={level.price} data-side={side}>
      <th scope="row">
        {index === 0 ? `Best ${side}` : side === "ask" ? "Ask" : "Bid"}
      </th>
      <td>{level.price}</td>
      <td>{level.quantity}</td>
    </tr>
  ));
}

export function InstitutionalOrderBook({
  asset,
  quoteCurrency,
  refreshKey,
}: {
  asset: string;
  quoteCurrency: string;
  refreshKey?: number;
}) {
  const query = new URLSearchParams({ asset, quoteCurrency }).toString();
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState<{
    query: string;
    book: Snapshot | null;
  }>();

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function refresh() {
      try {
        const book = await api<Snapshot>(
          "/institutional/orderbook?" + query,
          undefined,
          controller.signal,
        );
        if (
          book.asset !== asset ||
          book.quoteCurrency !== quoteCurrency ||
          !Array.isArray(book.bids) ||
          !Array.isArray(book.asks)
        ) {
          throw Error("Unexpected order book pair");
        }
        if (!controller.signal.aborted) setState({ query, book });
      } catch {
        if (!controller.signal.aborted) setState({ query, book: null });
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, pollDelay);
      }
    }

    void refresh();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [asset, quoteCurrency, query, refreshKey, revision]);

  const current = state?.query === query ? state : undefined;
  const book = current?.book;

  return (
    <section
      className="result-card institutional-order-book"
      aria-label="Institutional order book"
    >
      <header>
        <h2>Order book</h2>
        <button
          type="button"
          className="outline"
          onClick={() => setRevision((value) => value + 1)}
        >
          Refresh order book
        </button>
      </header>
      {!current ? (
        <p className="book-message">Loading order book…</p>
      ) : !book ? (
        <p className="book-message" role="status">
          Order book unavailable. Retrying…
        </p>
      ) : !book.asks.length && !book.bids.length ? (
        <p className="book-message">No open orders</p>
      ) : (
        <table aria-label={`${asset} / ${quoteCurrency} price levels`}>
          <thead>
            <tr>
              <th scope="col">Side</th>
              <th scope="col">Price ({quoteCurrency})</th>
              <th scope="col">Quantity ({asset})</th>
            </tr>
          </thead>
          <tbody>
            <BookRows levels={book.asks} side="ask" />
            <BookRows levels={book.bids} side="bid" />
          </tbody>
        </table>
      )}
    </section>
  );
}
