import { lazy, Suspense } from "react";
import type { Source, StructuredResult } from "./copilot";

const AssistantMarkdown = lazy(() => import("./AssistantMarkdown"));
export const dateTimeFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export function AnswerText({ text }: { text: string }) {
  return <Suspense fallback={<p dir="auto">{text}</p>}><AssistantMarkdown text={text} /></Suspense>;
}

export function Facts({ facts }: { facts?: Record<string, string> }) {
  return facts && Object.keys(facts).length > 0 ? <dl className="assistant-facts">
    {Object.entries(facts).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
  </dl> : null;
}

function ResultTable({ result }: { result: StructuredResult }) {
  if (!result.table) return null;
  const { columns, rows } = result.table;
  return <div className="assistant-table">
    <table>
      <thead><tr>{columns.map((label, index) => <th key={index} scope="col">{label}</th>)}</tr></thead>
      <tbody>{rows.map((row, rowIndex) => <tr key={rowIndex}>
        {row.map((cell, cellIndex) => <td key={cellIndex}>{cell}</td>)}
      </tr>)}</tbody>
    </table>
  </div>;
}

const resultNames: Record<string, string> = {
  get_pool_state: "Pool overview",
  get_pool_activity: "Recent swaps",
  get_price_impact: "Trade simulation",
  get_pool_twap: "Time-weighted price",
  get_market_price_gap: "Price comparison",
  compare_execution_routes: "Execution comparison",
  analyze_pool_risk: "Pool risk",
};

export function Results({ results, existingFacts }: { results?: StructuredResult[]; existingFacts?: Record<string, string> }) {
  if (!results?.length) return null;
  return results.map((result) => {
    const facts = Object.fromEntries(Object.entries(result.facts).filter(([label, value]) => existingFacts?.[label] !== value));
    if (!Object.keys(facts).length && !result.table) return null;
    return <section key={result.tool} className="assistant-result">
      {results.length > 1 && resultNames[result.tool] && <h3>{resultNames[result.tool]}</h3>}
      <Facts facts={facts} />
      <ResultTable result={result} />
    </section>;
  });
}

function utcTime(timestamp: number | null | undefined) {
  return typeof timestamp === "number" && Number.isFinite(timestamp)
    ? dateTimeFormat.format(timestamp * 1000)
    : undefined;
}

function explorerLinks(source: Source) {
  const links = source.poolExplorer || source.blockExplorer
    ? { "pool contract": source.poolExplorer, block: source.blockExplorer }
    : typeof source.explorer === "string" ? { explorer: source.explorer } : source.explorer ?? {};
  return Object.entries(links).flatMap(([label, url]) => {
    if (!url) return [];
    try {
      return new URL(url).protocol === "https:" ? [[label, url]] : [];
    } catch {
      return [];
    }
  });
}

export function Sources({ sources, onRefresh }: { sources?: Source[]; onRefresh?: () => void }) {
  if (!sources?.length) return null;
  return <details className="assistant-sources">
    <summary>Sources</summary>
    {sources.map((source, index) => {
      const facts: Record<string, string> = { Network: source.network, Status: source.status };
      if (source.chainId != null) facts["Chain ID"] = String(source.chainId);
      if (source.pool) facts["Pool address"] = source.pool;
      if (source.block != null) facts.Block = String(source.block);
      const observed = utcTime(source.observedAt);
      const fetched = utcTime(source.fetchedAt);
      if (observed) facts["Block time"] = observed;
      if (fetched) facts["Fetched at"] = fetched;
      return <section key={index}>
        <Facts facts={facts} />
        {explorerLinks(source).map(([label, url]) =>
          <a key={url} href={url} target="_blank" rel="noreferrer">Open {label}</a>)}
      </section>;
    })}
    {onRefresh && <button type="button" className="assistant-quiet" onClick={onRefresh}>Refresh market data</button>}
  </details>;
}
