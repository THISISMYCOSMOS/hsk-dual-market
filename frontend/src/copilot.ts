export type Value = string | boolean;
export type Field = "amount" | "price" | "hours" | "side" | "allowPartial" | "allowDex"
  | "fee" | "serviceFee" | "saving" | "allowAutoExecution";
export type ChatValues = Partial<Record<Field, Value>>;
export type MonitorRequest = {
  context: "retail" | "institution";
  orderId?: string;
  orderToken?: string;
};
export type ChatRequest = MonitorRequest & {
  current: ChatValues;
  text: string;
  walletAddress?: string;
  goalTarget?: string;
  goalDeadline?: number;
  conversationId?: string;
  forceRefresh?: boolean;
  pair?: string;
};
export type Source = {
  network: string;
  chainId?: number | null;
  pool?: string | null;
  block?: string | number | null;
  observedAt?: number | null;
  fetchedAt?: number | null;
  status: string;
  explorer?: string | Record<string, string> | null;
  poolExplorer?: string | null;
  blockExplorer?: string | null;
};
export type StructuredResult = {
  tool: string;
  state: string;
  facts: Record<string, string>;
  message?: string;
  source?: Source;
  table?: { columns: string[]; rows: string[][] };
};
export type Reply = {
  proposals: ChatValues;
  comparison: Partial<Record<Field, {
    relation: "same" | "new" | "conflict";
    effect: "unchanged" | "change" | "strengthen" | "weaken";
  }>>;
  question: string | null;
  unsupported: string | null;
  explanation: string | null;
  facts?: Record<string, string>;
  sources?: Source[];
  results?: StructuredResult[];
  conversationId?: string;
  needsWalletProof?: boolean;
};
type Message = { text: string; reply: Reply };
export type Conversation = {
  id: string;
  context: MonitorRequest["context"];
  title: string;
  createdAt: number;
  updatedAt: number;
};
type ChatEvent =
  | { type: "request_started"; conversationId?: string }
  | { type: "tool_started" | "tool_completed"; tool: string }
  | { type: "text_delta"; text: string }
  | { type: "structured_result"; result: StructuredResult[] }
  | { type: "source_metadata"; source: Source }
  | { type: "completed"; reply: Reply }
  | { type: "error"; message: string };

export async function copilotRequest(path: string, init: RequestInit, sessionToken?: string) {
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
  if (sessionToken) headers.set("Authorization", "Bearer " + sessionToken);
  const prefix = sessionToken ? "/institution-api" : "/engine";
  return fetch(prefix + "/agent" + path, {
    ...init,
    headers,
    cache: "no-store",
    credentials: sessionToken ? "omit" : "same-origin",
    redirect: "error",
  });
}

export async function chatStream(
  data: ChatRequest, signal: AbortSignal, receive: (event: ChatEvent) => void, sessionToken?: string,
): Promise<Reply> {
  const response = await copilotRequest("/chat/stream", {
    method: "POST",
    body: JSON.stringify(data),
    signal,
  }, sessionToken);
  if (!response.ok || !response.body) throw Error("Chat stream unavailable.");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let pending = "";
  let sources: Source[] = [];
  let results: StructuredResult[] = [];
  let conversationId: string | undefined;

  function readLine(line: string): Reply | undefined {
    if (!line.trim()) return;
    const event = JSON.parse(line) as ChatEvent;
    if (event.type === "error") throw Error(event.message || "Chat stream failed.");
    if (event.type === "request_started") conversationId = event.conversationId;
    if (event.type === "source_metadata") sources = [...sources, event.source];
    if (event.type === "structured_result") results = event.result;
    if (event.type === "completed") {
      return {
        ...event.reply,
        conversationId: event.reply.conversationId ?? conversationId,
        sources: event.reply.sources ?? sources,
        results: event.reply.results ?? results,
      };
    }
    receive(event);
  }

  try {
    while (!signal.aborted) {
      const { done, value } = await reader.read();
      pending += decoder.decode(value, { stream: !done });
      const lines = pending.split("\n");
      pending = lines.pop() ?? "";
      if (done && pending) lines.push(pending);
      for (const line of lines) {
        const reply = readLine(line);
        if (reply) return reply;
      }
      if (done) break;
    }
    throw Error("Chat stream closed before the reply finished.");
  } finally {
    await reader.cancel().catch(() => {});
  }
}

function historyPath(context: MonitorRequest["context"], sessionToken?: string, id?: string) {
  const path = id ? "/conversations/" + encodeURIComponent(id) : "/conversations";
  return !sessionToken && context === "institution" ? path + "?context=institution" : path;
}

export async function conversations(context: MonitorRequest["context"], signal: AbortSignal, sessionToken?: string): Promise<Conversation[]> {
  const response = await copilotRequest(historyPath(context, sessionToken), { signal }, sessionToken);
  if (!response.ok) throw Error("Chat history unavailable.");
  const data: { conversations: Conversation[] } = await response.json();
  return data.conversations;
}

export async function conversation(
  id: string, context: MonitorRequest["context"], signal: AbortSignal, sessionToken?: string,
): Promise<Conversation & { messages: Message[] }> {
  const response = await copilotRequest(historyPath(context, sessionToken, id), { signal }, sessionToken);
  if (!response.ok) throw Error("Conversation unavailable.");
  return response.json();
}

export async function deleteConversation(id: string, context: MonitorRequest["context"], signal: AbortSignal, sessionToken?: string) {
  const response = await copilotRequest(historyPath(context, sessionToken, id), { method: "DELETE", signal }, sessionToken);
  if (!response.ok) throw Error("Conversation could not be removed.");
}
