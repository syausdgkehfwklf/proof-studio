export type Model = {
  id: string;
  name: string;
  model: string;
  provider: string;
  endpoint: string;
  max_tokens: number;
  temperature: number;
  fallback: string | null;
  has_key: boolean;
  thinking: boolean;
  probe_status: string | null;
  probed_at: string | null;
  probe_ms: number | null;
  probe_tokens: number | null;
};
export type Agent = {
  id: string;
  name: string;
  model_id: string;
  capability: string;
  prompt: string;
  enabled: boolean;
  kb: boolean;
  memory: boolean;
  delegates: string[];
  revision: number;
  output_mode: string;
};
export type Chunk = {
  body: string;
  page: number;
  part: number;
  revision: number;
  title: string;
  score?: number;
};
export type Source = {
  id: string;
  title: string;
  pages: number;
  revision: number;
  updated: string;
  chunks: number;
};
export type Task = {
  task_id: string;
  parent_task_id: string | null;
  sender: string;
  receiver: string;
  created: string;
  finished: string;
  input: string;
  status: string;
  task_type: string;
  result: string;
  error: string;
  warning: string;
  revision: number;
  citations: Chunk[];
  student_id: string | null;
  score: number | null;
};
export type State = {
  agents: Agent[];
  models: Model[];
  sources: Source[];
  tasks: Task[];
  courses: { id: string; title: string }[];
  students: { id: string; alias: string; course_id: string }[];
  calls: {
    id: number;
    name: string;
    duration_ms: number;
    tokens: number;
    status: string;
    created: string;
    task_id: string;
  }[];
  stats: {
    calls: number;
    tasks: number;
    knowledge: number;
    interactions: number;
    evaluations: number;
    chunks: number;
  };
};
export type History = {
  interactions: { task_id: string; question: string; answer: string }[];
  evaluations: { task_id: string; feedback: string; score: string }[];
};

const tokenName = "teaching-session";
const fragment = new URLSearchParams(location.hash.slice(1));
const login = fragment.get("ticket");
export const openModels = fragment.get("page") === "models";
export const openMaterials = fragment.get("page") === "materials";
export const openLibrary = fragment.get("page") === "library" || openMaterials;
export function remember(token: string) {
  if (token) sessionStorage.setItem(tokenName, token);
  else sessionStorage.removeItem(tokenName);
}
if (login) {
  remember(login);
  history.replaceState(null, "", location.pathname);
}

export async function api<T = unknown>(
  path: string,
  body?: unknown,
  method?: string,
): Promise<T> {
  const form = body instanceof FormData;
  const controller = new AbortController();
  const timer = setTimeout(
    () => controller.abort(),
    path.startsWith("/materials")
      ? 1800000
      : path === "/sources"
        ? 300000
        : 120000,
  );
  try {
    const res = await fetch("/api" + path, {
      headers: {
        ...(form ? {} : { "Content-Type": "application/json" }),
        Authorization: "Bearer " + (sessionStorage.getItem(tokenName) || ""),
      },
      method: method ?? (body ? "POST" : "GET"),
      signal: controller.signal,
      body: form ? body : body ? JSON.stringify(body) : undefined,
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      if (res.status === 401) window.dispatchEvent(new Event("locked"));
      throw new Error(data.detail || "服务暂不可用，请检查连接");
    }
    return await res.json();
  } catch (e) {
    if (e instanceof TypeError)
      throw new Error("无法连接服务，请检查本地服务是否启动");
    if (e instanceof DOMException)
      throw new Error("请求超时，请刷新查看执行记录");
    throw e;
  } finally {
    clearTimeout(timer);
  }
}
export function agentPayload(a: Agent) {
  const {
    name,
    model_id,
    capability,
    prompt,
    enabled,
    kb,
    memory,
    delegates,
    output_mode,
  } = a;
  return {
    name,
    model_id,
    capability,
    prompt,
    enabled,
    kb,
    memory,
    delegates,
    output_mode,
  };
}
export const fmt = (s: string) =>
  new Date(s).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
export const modelName = "Qwen2.5-0.5B-Instruct";
