import { useState, useEffect, memo, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  Boxes,
  Bot,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  Database,
  FileText,
  FlaskConical,
  FolderOpen,
  History as HistoryIcon,
  Layers,
  LayoutGrid,
  LockKeyhole,
  Menu,
  Orbit,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Search,
  Server,
  Trash2,
  Upload,
  Workflow,
  X,
  Zap,
} from "lucide-react";
import {
  api,
  agentPayload,
  remember,
  fmt,
  modelName,
  openModels,
  openLibrary,
  type Model,
  type Agent,
  type State,
  type Source,
  type Task,
  type Chunk,
  type History,
} from "./api";
import {
  isOfficial,
  OfficialCard,
  OfficialSettings,
  OfficialProbe,
} from "./OfficialModels";
import "./style.css";
import { CourseLibrary } from "./CourseLibrary";

const pages = [
  ["开发概览", LayoutGrid, ""],
  ["智能体管理", Bot, "注册智能体，设置模型、提示词、记忆与协作权限。"],
  ["协作调试", Workflow, "选择任务接收者，检查每一次调用的输入、回传与耗时。"],
  ["模型管理", Boxes, "连接本机或兼容接口，测试响应并按角色分配模型。"],
  ["课程知识库", BookOpen, "共享课程资料，按关键词和语义检索可核对的出处。"],
  ["教学数据库", Database, "管理课程与学生代号，检查交互和评价记录的归属。"],
  [
    "运行日志",
    Activity,
    "查看最近 60 次模型调用。重试和备用模型各自计入一次调用。",
  ],
] as const;

const Art = memo(function Art() {
  // A tilted, twisted ribbon projected into the banner.
  const lines = Array.from({ length: 104 }, (_, i) => {
    const t = (i / 104) * Math.PI * 2;
    const points = Array.from({ length: 65 }, (_, j) => {
      const v = (j / 64) * Math.PI * 2;
      const r = 118 + (32 + 12 * Math.sin(3 * t)) * Math.cos(v);
      const x = r * Math.cos(t),
        y = r * Math.sin(t),
        z = 53 * Math.sin(t * 2 + 0.4) + 43 * Math.sin(v);
      return (
        (222 + x * 0.99 + y * 0.22).toFixed(2) +
        "," +
        (112 + y * 0.57 + z * 0.84 - x * 0.31).toFixed(2)
      );
    });
    return (
      <polyline
        points={points.join(" ")}
        key={i}
        fill="none"
        stroke={i > 49 ? "#7256ed" : "#4c48df"}
        opacity=".66"
        strokeWidth="1.05"
      />
    );
  });
  return (
    <svg className="art" viewBox="0 0 440 225" aria-hidden="true">
      <defs>
        <radialGradient id="halo">
          <stop stopColor="#afa1ff" />
          <stop offset="1" stopColor="#dbd6ff" stopOpacity="0" />
        </radialGradient>
      </defs>
      <ellipse
        cx="235"
        cy="114"
        rx="209"
        ry="138"
        fill="url(#halo)"
        opacity=".78"
      />
      <g transform="rotate(-9 220 112)">{lines}</g>
      <g fill="#685add">
        <circle cx="62" cy="110" r="4" />
        <circle cx="382" cy="54" r="6" />
        <circle cx="332" cy="200" r="2" />
      </g>
      <path
        d="M40 55h14M47 48v14M377 148h18m-9-9v18"
        stroke="#9788f5"
        strokeWidth="1.5"
      />
    </svg>
  );
});
const Logo = () => (
  <div className="logo">
    <div>
      <Layers size={25} />
    </div>
    <strong>知序</strong>
    <small>开发者</small>
  </div>
);
const Badge = ({ value }: { value: string }) => (
  <span className={"badge " + value}>
    {(
      {
        done: "成功",
        failed: "失败",
        running: "进行中",
        timeout: "超时",
        on: "已启用",
        off: "已停用",
        warn: "需核验",
      } as Record<string, string>
    )[value] || value}
  </span>
);
function Field({ title, children }: { title: string; children: ReactNode }) {
  return (
    <label className="field">
      <span>{title}</span>
      {children}
    </label>
  );
}
const Blank = ({ children }: { children: ReactNode }) => (
  <div className="blank">
    <FolderOpen size={25} />
    {children}
  </div>
);
const chunks = (arr: Chunk[]) =>
  arr.map((h, i) => (
    <article className="chunk" key={i}>
      <b>
        {h.title} · 第 {h.page} 页
      </b>{" "}
      <small>
        片段 {h.part} {h.revision ? " · v" + h.revision : ""}{" "}
        {h.score != null ? " · 检索分 " + h.score.toFixed(3) : ""}
      </small>
      <p>{h.body}</p>
    </article>
  ));
type Panel = {
  kind:
    | "model"
    | "agent"
    | "source"
    | "probe"
    | "trace"
    | "preview"
    | "student"
    | "course"
    | "records"
    | "versions"
    | "grade"
    | "delete";
  id?: string;
};
function App() {
  const [s, setState] = useState<State | null>(null),
    [page, tab] = useState(openModels ? 3 : openLibrary ? 4 : 0),
    [panel, setPanel] = useState<Panel | null>(null);
  const [health, setHealth] = useState<{
    postgres: string;
    vector: string;
  } | null>(null);
  const [menu, setMenu] = useState(false),
    [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [note, say] = useState("");
  const [locked, lock] = useState(false),
    [token, setToken] = useState(""),
    [query, setQuery] = useState("素数有无穷多个");
  const [hits, setHits] = useState<Chunk[] | null>(null),
    [result, setResult] = useState(""),
    [lookup, setLookup] = useState<Chunk[]>([]);
  const [tasks, trace] = useState<Task[]>([]),
    [record, setRecord] = useState<History>(),
    [versions, setVersions] = useState<
      { revision: number; config: Agent; created: string }[]
    >([]);
  const [agent, setAgent] = useState("relay"),
    [mode, setMode] = useState("lookup"),
    [student, setStudent] = useState("");
  const [question, setQuestion] = useState(
    "证明素数有无穷多个时，为什么 q 可以整除 P？",
  );
  const [provider, selectProvider] = useState("compatible");
  const [filter, search] = useState("");
  async function refresh() {
    const h = await api<{ postgres: string; vector: string }>("/health").catch(
      () => null,
    );
    setHealth(h);
    if (!h) throw new Error("服务未连接，请启动本地服务后刷新");
    const data = await api<State>("/state");
    setState(data);
    lock(false);
  }
  async function work(fn: () => Promise<unknown>, reload = true) {
    wait(true);
    fail("");
    say("");
    try {
      await fn();
      if (reload) await refresh();
    } catch (e) {
      fail((e as Error).message);
      if (reload) await refresh().catch(() => {});
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    const logout = () => {
      lock(true);
      setState(null);
      setPanel(null);
      setToken("");
      remember("");
    };
    window.addEventListener("locked", logout);
    work(refresh, false);
    const tick = setInterval(
      () =>
        api<{ postgres: string; vector: string }>("/health")
          .then(setHealth)
          .catch(() => setHealth(null)),
      20000,
    );
    return () => {
      clearInterval(tick);
      window.removeEventListener("locked", logout);
    };
  }, []);
  useEffect(() => {
    if (note) {
      const timer = setTimeout(() => say(""), 3800);
      return () => clearTimeout(timer);
    }
  }, [note]);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => {
      if (!busy && e.key === "Escape") {
        setPanel(null);
        setMenu(false);
        fail("");
      }
    };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [busy]);
  function go(i: number) {
    tab(i);
    setPanel(null);
    setMenu(false);
    search("");
    fail("");
    window.scrollTo(0, 0);
  }
  if (!s)
    return (
      <main className="login">
        <section>
          <Art />
          <Logo />
          <h1>
            {locked
              ? "打开开发工作台"
              : health
                ? "正在准备工作台"
                : "连接本地服务"}
          </h1>
          {locked && (
            <>
              <p>
                双击项目目录里的「启动工作台.cmd」可自动进入。也可粘贴本机
                .runtime/console.key 中的开发者凭据。
              </p>
              <input
                type="password"
                placeholder="本机开发者凭据"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                autoComplete="off"
              />
            </>
          )}
          {error && !error.includes("本机开发者") && (
            <p className="alert">{error}</p>
          )}
          <button
            className="primary"
            disabled={busy}
            onClick={() => {
              if (locked) remember(token.trim());
              work(refresh, false);
            }}
          >
            {busy ? "连接中…" : locked ? "进入工作台" : "重新连接"}
            <ArrowRight />
          </button>
        </section>
      </main>
    );
  const { models, agents, sources, stats } = s;
  const direct = models.filter(isOfficial);
  const others = models.filter((x) => !isOfficial(x));
  const available = [...others, ...direct.filter((x) => x.has_key)];
  const current = agents.find((a) => a.id === agent);
  const findAgent = (id: string) => agents.find((a) => a.id === id);
  const general = agents.filter((x) => x.output_mode !== "proof");
  const debugTargets = (item?: Agent) =>
    item?.delegates.filter((id) => findAgent(id)?.output_mode !== "proof") ??
    [];
  const findModel = (id: string) => models.find((m) => m.id === id);
  const open = (kind: Panel["kind"], id?: string) => {
    fail("");
    say("");
    setResult("");
    setLookup([]);
    trace([]);
    setRecord(undefined);
    setVersions([]);
    selectProvider(findModel(id || "")?.provider || "compatible");
    setPanel({ kind, id });
    if (kind === "preview")
      work(async () => setLookup(await api("/sources/" + id)), false);
    if (kind === "trace")
      work(async () => trace(await api("/tasks/" + id)), false);
    if (kind === "records")
      work(
        async () => setRecord(await api("/students/" + id + "/records")),
        false,
      );
    if (kind === "versions")
      work(
        async () => setVersions(await api("/agents/" + id + "/versions")),
        false,
      );
  };
  const close = () => {
    if (!busy) {
      setPanel(null);
      fail("");
    }
  };
  const choose = (id: string, solo = false) => {
    setAgent(id);
    setMode(solo ? "debug" : debugTargets(findAgent(id))[0] || "debug");
  };
  const debug = (id: string) => {
    choose(id, true);
    go(2);
  };
  const act = async () => {
    const id = crypto.randomUUID();
    await work(async () => {
      await api("/tasks", {
        task_id: id,
        receiver: agent,
        input: question,
        task_type: mode === "debug" ? "debug" : "collaborate",
        route: mode === "debug" || mode === "auto" ? [] : [mode],
        context: { student_id: student || null },
      });
      trace(await api("/tasks/" + id));
      setPanel({ kind: "trace", id });
    });
  };
  const pid = panel?.id || "",
    kind = panel?.kind;
  const m = findModel(pid),
    a = findAgent(pid),
    doc = sources.find((x) => x.id === pid);
  const official = m && isOfficial(m) ? m : null;
  const list = agents.filter((x) =>
    (x.name + x.capability).toLowerCase().includes(filter.toLowerCase()),
  );
  const titles = {
    model: official?.name ?? (m ? "编辑模型" : "添加模型"),
    agent: a ? "编辑智能体" : "新建智能体",
    probe: official ? "验证连接" : "测试模型",
    preview: "资料片段",
    trace: "任务详情",
    source: doc ? "更新资料" : "导入资料",
    student: "添加学生代号",
    course: "添加课程",
    records: "学习记录",
    versions: "版本历史",
    grade: "记录人工评价",
    delete: "移除资料",
  };
  const recent = (limit: number) => (
    <div className="recent">
      {!s.tasks.length ? (
        <Blank>运行一次调试后查看任务</Blank>
      ) : (
        s.tasks.slice(0, limit).map((t) => (
          <button
            className="taskRow"
            onClick={() => open("trace", t.task_id)}
            key={t.task_id}
          >
            <div className={"icon " + (t.warning ? "orange" : "")}>
              <Workflow />
            </div>
            <div className="grow">
              <strong>{t.input}</strong>
              <small>
                {findAgent(t.receiver)?.name} · {fmt(t.created)}
              </small>
            </div>
            <Badge value={t.warning ? "warn" : t.status} />
            <ChevronRight />
          </button>
        ))
      )}
    </div>
  );
  const add = (what: Panel["kind"], text: string) => (
    <button className="primary" onClick={() => open(what)}>
      <Plus />
      {text}
    </button>
  );
  const rowAgent = (item: Agent, overview = false) => (
    <div key={item.id} className="agentRow">
      <div className={"icon " + (item.kb ? "blue" : "purple")}>
        {item.kb ? <Search /> : <Bot />}
      </div>
      <div className="grow">
        <strong>{item.name}</strong>
        <small>{item.capability}</small>
      </div>
      {!overview && (
        <div className="modelCell">
          <strong>{findModel(item.model_id)?.name}</strong>
          <small>
            {item.output_mode === "proof"
              ? "课程知识库 · 授权任务"
              : (item.kb ? "课程知识库" : "无知识库") +
                " · " +
                item.delegates.length +
                " 个协作对象"}
          </small>
        </div>
      )}
      <Badge value={item.enabled ? "on" : "off"} />
      <div className="actions">
        {!overview && (
          <>
            <button
              title="切换启停"
              className="plain"
              disabled={busy}
              onClick={() =>
                work(async () => {
                  await api(
                    "/agents/" + item.id,
                    { ...agentPayload(item), enabled: !item.enabled },
                    "PUT",
                  );
                })
              }
            >
              {item.enabled ? "停用" : "启用"}
            </button>
            <button
              title="版本历史"
              className="square"
              onClick={() => open("versions", item.id)}
            >
              <HistoryIcon />
            </button>
          </>
        )}
        {item.output_mode === "proof" ? (
          <button className="plain" onClick={() => open("versions", item.id)}>
            查看配置
          </button>
        ) : (
          <>
            <button
              className="plain"
              disabled={!item.enabled}
              onClick={() => debug(item.id)}
            >
              调试
            </button>
            <button
              title="编辑智能体"
              className="square"
              onClick={() => open("agent", item.id)}
            >
              <Pencil />
            </button>
          </>
        )}
      </div>
    </div>
  );
  const nums = [
    [Bot, "智能体", agents.length, 1, "violet"],
    [Boxes, "模型配置", models.length, 3, "blue"],
    [
      BookOpen,
      stats.knowledge ? "知识条目" : "知识片段",
      stats.knowledge || stats.chunks,
      4,
      "teal",
    ],
    [Workflow, "累计任务", stats.tasks, 2, "orange"],
  ] as const;
  const tableCalls = (
    <div className="wide">
      <table>
        <thead>
          <tr>
            <th>模型</th>
            <th>时间</th>
            <th>任务</th>
            <th>耗时</th>
            <th>Token</th>
            <th>状态</th>
          </tr>
        </thead>
        <tbody>
          {s.calls.map((c) => (
            <tr key={c.id}>
              <td>{c.name}</td>
              <td>{fmt(c.created)}</td>
              <td>
                {c.task_id ? (
                  <button
                    className="plain"
                    onClick={() => open("trace", c.task_id)}
                  >
                    {c.task_id.slice(0, 12)}
                  </button>
                ) : (
                  "连接测试"
                )}
              </td>
              <td>{c.duration_ms} ms</td>
              <td>{c.tokens ?? "—"}</td>
              <td>
                <Badge value={c.status} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!s.calls.length && <Blank>尚未调用模型</Blank>}
    </div>
  );
  return (
    <div className="app">
      {menu && <div className="navMask" onClick={() => setMenu(false)} />}
      <aside className={menu ? "opened" : ""}>
        <Logo />
        <nav>
          {pages.map(([name, Icon], i) => (
            <div key={name}>
              {[0, 3, 6].includes(i) && (
                <h6>{i === 0 ? "工作空间" : i === 3 ? "资源管理" : "系统"}</h6>
              )}
              <button
                className={page === i ? "active" : ""}
                onClick={() => go(i)}
              >
                <Icon />
                {name}
              </button>
            </div>
          ))}
        </nav>
        <div className="foot">
          <div className="avatar">开</div>
          <div className="grow">
            <strong>本地开发者</strong>
            <small>个人工作空间</small>
          </div>
          <button
            className="square"
            title="锁定工作台"
            onClick={() => {
              remember("");
              location.reload();
            }}
          >
            <LockKeyhole />
          </button>
        </div>
      </aside>
      <div className="column">
        <header>
          <button className="square mobile" onClick={() => setMenu(true)}>
            <Menu />
          </button>
          <span className="trail">
            工作台 <ChevronRight />
          </span>
          <b>{pages[page][0]}</b>
          <div className="spacer" />
          <span className={"health " + (!health ? "down" : "")}>
            <i />
            {health ? "服务已连接" : "服务离线"}
          </span>
          <button
            className="square"
            title="刷新数据"
            disabled={busy}
            onClick={() =>
              work(async () => {
                await refresh();
                say("数据已刷新");
              }, false)
            }
          >
            <RefreshCw />
          </button>
        </header>
        <main>
          {!health && (
            <div className="alert">连接已中断，请检查本机服务后刷新。</div>
          )}
          {page === 0 ? (
            <>
              <section className="hero">
                <Art />
                <div className="heroText">
                  <div className="label">
                    <Orbit /> KNOWLEDGE STUDIO
                  </div>
                  <h1>教学智能体工作台</h1>
                  <p>管理模型与课程知识，验证智能体间的协作流程。</p>
                  <div className="actions">
                    {add("agent", "新建智能体")}
                    <button onClick={() => go(2)}>
                      <Play />
                      协作调试
                    </button>
                  </div>
                </div>
              </section>
              <div className="metrics">
                {nums.map(([Icon, title, value, target, color]) => (
                  <button
                    className="metric"
                    key={title}
                    onClick={() => go(target)}
                  >
                    <div className={"icon " + color}>
                      <Icon />
                    </div>
                    <div>
                      <span>{title}</span>
                      <b>{value}</b>
                    </div>
                    <ArrowUpRight />
                  </button>
                ))}
              </div>
              <div className="split">
                <section>
                  <div className="heading">
                    <h2>我的智能体</h2>
                    <button className="plain" onClick={() => go(1)}>
                      管理 <ChevronRight />
                    </button>
                  </div>
                  {agents.slice(0, 4).map((item) => rowAgent(item, true))}
                </section>
                <section>
                  <div className="heading">
                    <h2>最近任务</h2>
                    <button className="plain" onClick={() => go(2)}>
                      全部 <ChevronRight />
                    </button>
                  </div>
                  {recent(4)}
                </section>
              </div>
              <section className="infra">
                <div className="heading">
                  <h2>运行环境</h2>
                  <small>本地工作空间</small>
                </div>
                <div className="resources">
                  {[
                    [Server, "PostgreSQL", health?.postgres || "未连接"],
                    [Database, "pgvector", health?.vector || "未连接"],
                    [
                      Layers,
                      "课程知识库",
                      stats.knowledge
                        ? stats.knowledge + " 条知识"
                        : sources.length + " 份资料",
                    ],
                    [Activity, "模型调用", stats.calls + " 次"],
                  ].map(([Icon, name, val]: any) => (
                    <div key={name}>
                      <Icon />
                      <span>{name}</span>
                      <b>{val}</b>
                    </div>
                  ))}
                </div>
              </section>
            </>
          ) : (
            <div className="title">
              <div>
                <h1>{pages[page][0]}</h1>
                <p>{pages[page][2]}</p>
              </div>
              {page === 1 ? (
                add("agent", "新建智能体")
              ) : page === 3 ? (
                add("model", "添加模型")
              ) : page === 4 ? (
                  <button className="primary" aria-label="导入资料" onClick={() => open("source")}>
                  <Upload />
                    导入普通资料
                </button>
              ) : null}
            </div>
          )}
          {page === 1 && (
            <section>
              <div className="heading">
                <h2>全部角色 · {agents.length}</h2>
                <div className="filter">
                  <Search />
                  <input
                    aria-label="搜索角色"
                    value={filter}
                    onChange={(e) => search(e.target.value)}
                    placeholder="搜索名称或能力"
                  />
                </div>
              </div>
              {list.map((x) => rowAgent(x))}
              {!list.length && <Blank>没有匹配的角色</Blank>}
            </section>
          )}
          {page === 2 && (
            <div className="split">
              <section>
                <div className="heading">
                  <h2>发起任务</h2>
                  <FlaskConical />
                </div>
                <div className="form">
                  <Field title="任务接收者">
                    <select
                      value={agent}
                      onChange={(e) => choose(e.target.value)}
                    >
                      {general.map((x) => (
                        <option key={x.id} value={x.id} disabled={!x.enabled}>
                          {x.name}
                          {x.enabled ? "" : "（停用）"}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field title="调用方式">
                    <select
                      value={mode}
                      onChange={(e) => setMode(e.target.value)}
                    >
                      <option value="debug">独立调试</option>
                      {!!debugTargets(current).length && (
                        <option value="auto">根据任务自动选择协作对象</option>
                      )}
                      {debugTargets(current).map((k) => (
                        <option
                          key={k}
                          value={k}
                          disabled={!findAgent(k)?.enabled}
                        >
                          指定协作 · {findAgent(k)?.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <div className="path">
                    <Bot /> {current?.name} <ArrowRight />{" "}
                    {mode === "auto"
                      ? "由模型决定"
                      : mode === "debug"
                        ? "直接回答"
                        : findAgent(mode)?.name}{" "}
                    <ArrowRight /> 回传
                  </div>
                  <Field title="关联学习记录">
                    <select
                      value={student}
                      onChange={(e) => setStudent(e.target.value)}
                    >
                      <option value="">仅调试，不记录学生数据</option>
                      {s.students.map((x) => (
                        <option value={x.id} key={x.id}>
                          {x.alias} ·{" "}
                          {s.courses.find((c) => c.id === x.course_id)?.title}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field title="任务内容">
                    <textarea
                      rows={4}
                      value={question}
                      onChange={(e) => setQuestion(e.target.value)}
                    />
                  </Field>
                  <button
                    className="primary"
                    onClick={act}
                    disabled={busy || !current?.enabled || !question.trim()}
                  >
                    <Play />
                    {busy ? "执行中…" : "运行任务"}
                  </button>
                  <small>
                    调试结果用于验证调用链。模型生成的数学内容请对照出处核验。
                  </small>
                </div>
              </section>
              <section>
                <div className="heading">
                  <h2>任务记录</h2>
                  <small>最近 80 条主任务</small>
                </div>
                <div className="scroll">{recent(80)}</div>
              </section>
            </div>
          )}
          {page === 3 && (
            <>
              {direct.length > 0 && (
                <div className="officialGrid">
                  {direct.map((x) => (
                    <OfficialCard
                      key={x.id}
                      model={x}
                      edit={() => open("model", x.id)}
                      probe={() => open("probe", x.id)}
                    />
                  ))}
                </div>
              )}
              <div className="cards">
                {others.map((x) => (
                  <section key={x.id}>
                    <div className="heading">
                      <div className="icon">
                        <Boxes />
                      </div>
                      <h2>{x.name}</h2>
                      <button
                        className="square"
                        title="编辑模型"
                        onClick={() => open("model", x.id)}
                      >
                        <Pencil />
                      </button>
                    </div>
                    <div className="form">
                      <strong>{x.model}</strong>
                      <span>
                        {x.provider === "local"
                          ? "本地推理 · ONNX Runtime"
                          : x.endpoint}
                      </span>
                      <small>
                        温度 {x.temperature} · 上限 {x.max_tokens} tokens ·{" "}
                        {agents.filter((a) => a.model_id === x.id).length}{" "}
                        个角色
                      </small>
                      <button onClick={() => open("probe", x.id)}>
                        <Zap />
                        测试连接
                      </button>
                    </div>
                  </section>
                ))}
              </div>
              <section>
                <div className="heading">
                  <h2>最近调用</h2>
                  <button className="plain" onClick={() => go(6)}>
                    运行日志 <ChevronRight />
                  </button>
                </div>
                {tableCalls}
              </section>
            </>
          )}
          {page === 4 && (
            <CourseLibrary
              enabled={stats.knowledge !== undefined}
              sourceCount={sources.length}
              refresh={refresh}
            >
              <div className="split">
                <section>
                  <div className="heading">
                    <h2>普通资料与摘编</h2>
                    <small>{stats.chunks} 个片段</small>
                  </div>
                  {sources.map((x) => (
                    <div className="file" key={x.id}>
                      <div className="icon teal">
                        <FileText />
                      </div>
                      <div className="grow">
                        <strong>{x.title}</strong>
                        <small>
                          {x.pages} 页 · {x.chunks} 片段 · v{x.revision} ·{" "}
                          {fmt(x.updated)}
                        </small>
                        <div className="actions">
                          <button
                            className="plain"
                            onClick={() => open("preview", x.id)}
                          >
                            查看
                          </button>
                          <button
                            className="plain"
                            onClick={() => open("source", x.id)}
                          >
                            更新
                          </button>
                          <button
                            title="删除"
                            className="square"
                            onClick={() => open("delete", x.id)}
                          >
                            <Trash2 />
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                  {!sources.length && <Blank>请先导入课程资料</Blank>}
                </section>
                <section>
                  <div className="heading">
                    <h2>普通资料检索</h2>
                    <small>关键词 + 向量</small>
                  </div>
                  <form
                    className="form"
                    onSubmit={(e) => {
                      e.preventDefault();
                      work(
                        async () =>
                          setHits(
                            (
                              await api<{ hits: Chunk[] }>("/search", {
                                input: query,
                              })
                            ).hits,
                          ),
                        false,
                      );
                    }}
                  >
                    <div className="actions">
                      <input
                        required
                        aria-label="检索内容"
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                      />
                      <button className="primary" disabled={busy}>
                        <Search />
                        检索
                      </button>
                    </div>
                    {hits === null ? (
                      <small>
                        输入课件中的概念或完整问题，核对来源和页码。
                      </small>
                    ) : hits.length ? (
                      chunks(hits)
                    ) : (
                      <Blank>未找到可靠的课程依据</Blank>
                    )}
                  </form>
                </section>
              </div>
            </CourseLibrary>
          )}
          {page === 5 && (
            <>
              <div className="dataCounts">
                {[
                  ["课程", s.courses.length],
                  ["学生代号", s.students.length],
                  ["交互记录", stats.interactions],
                  ["人工评价", stats.evaluations],
                ].map(([k, v]) => (
                  <div key={k}>
                    {k}
                    <strong>{v}</strong>
                  </div>
                ))}
              </div>
              <div className="split">
                <section>
                  <div className="heading">
                    <h2>课程</h2>
                    {add("course", "新增课程")}
                  </div>
                  {s.courses.map((c) => (
                    <div className="file" key={c.id}>
                      <div className="icon">
                        <BookOpen />
                      </div>
                      <div className="grow">
                        <strong>{c.title}</strong>
                        <small>
                          {
                            s.students.filter((x) => x.course_id === c.id)
                              .length
                          }{" "}
                          个学生代号
                        </small>
                      </div>
                    </div>
                  ))}
                  {!s.courses.length && <Blank>暂无课程</Blank>}
                </section>
                <section>
                  <div className="heading">
                    <h2>学生记录</h2>
                    {add("student", "添加代号")}
                  </div>
                  {s.students.map((x) => (
                    <button
                      className="taskRow"
                      key={x.id}
                      onClick={() => open("records", x.id)}
                    >
                      <div className="grow">
                        <strong>{x.alias}</strong>
                        <small>
                          {s.courses.find((c) => c.id === x.course_id)?.title}
                        </small>
                      </div>
                      <ChevronRight />
                    </button>
                  ))}
                  {!s.students.length && <Blank>目前没有学生数据</Blank>}
                </section>
              </div>
            </>
          )}
          {page === 6 && (
            <section>
              <div className="heading">
                <h2>调用明细 · {stats.calls}</h2>
                <small>未返回用量时显示 —</small>
              </div>
              {tableCalls}
            </section>
          )}
        </main>
      </div>
      {panel && (
        <div
          className="overlay"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) close();
          }}
        >
          <section
            className="drawer"
            role="dialog"
            aria-modal="true"
            aria-label={titles[panel.kind]}
          >
            <div className="heading">
              <h2>{titles[panel.kind]}</h2>
              <button
                title="关闭"
                disabled={busy}
                onClick={close}
                className="square"
              >
                <X />
              </button>
            </div>
            <form
              className="form"
              key={panel.kind + pid}
              onSubmit={(e) => {
                e.preventDefault();
                const f = new FormData(e.currentTarget);
                const val = (k: string) => String(f.get(k) ?? "").trim();
                const save = (url: string, obj: unknown) =>
                  api(url + (pid ? "/" + pid : ""), obj, pid ? "PUT" : "POST");
                work(async () => {
                  switch (kind) {
                    case "model":
                      if (official) {
                        await api(
                          "/models/" + pid + "/official",
                          {
                            key: val("key"),
                            clear_key: f.has("clear"),
                            thinking: f.has("thinking"),
                            temperature: Number(val("temp")),
                            max_tokens: Number(val("max")),
                          },
                          "PUT",
                        );
                        break;
                      }
                      await save("/models", {
                        name: val("name"),
                        provider,
                        model: provider === "local" ? modelName : val("model"),
                        endpoint: val("endpoint"),
                        key: val("key"),
                        clear_key: f.has("clear"),
                        temperature: Number(val("temp")),
                        max_tokens: Number(val("max")),
                        fallback: val("fallback") || null,
                      });
                      break;
                    case "probe":
                      setResult(
                        (
                          await api<{ answer: string }>(
                            "/models/" + pid + "/test",
                            { input: val("input") },
                          )
                        ).answer,
                      );
                      return;
                    case "agent":
                      await save("/agents", {
                        name: val("name"),
                        capability: val("capability"),
                        model_id: val("model"),
                        prompt: val("prompt"),
                        kb: f.has("kb"),
                        memory: f.has("memory"),
                        enabled: f.has("enabled"),
                        delegates: f.getAll("delegates"),
                        output_mode: val("output"),
                      });
                      break;
                    case "source":
                      if (pid) f.set("replace", pid);
                      await api("/sources", f);
                      setHits(null);
                      break;
                    case "delete":
                      await api("/sources/" + pid, undefined, "DELETE");
                      setHits(null);
                      break;
                    case "course":
                      await api("/courses", { title: val("title") });
                      break;
                    case "student":
                      setResult(
                        (
                          await api<{ access_token: string }>("/students", {
                            alias: val("alias"),
                            course_id: val("course"),
                          })
                        ).access_token,
                      );
                      return;
                    case "grade":
                      await api("/evaluations", {
                        task_id: pid,
                        score: Number(val("score")),
                        feedback: val("feedback"),
                      });
                      break;
                    default:
                      return;
                  }
                  setPanel(null);
                  say(kind === "delete" ? "已移除资料" : "已保存");
                });
              }}
            >
              {kind === "agent" && (
                <>
                  <Field title="智能体名称">
                    <input
                      name="name"
                      defaultValue={a?.name}
                      required
                      maxLength={80}
                      placeholder="为角色命名"
                    />
                  </Field>
                  <Field title="能力说明">
                    <input
                      name="capability"
                      required
                      defaultValue={a?.capability}
                      placeholder="其他角色将根据此描述选择协作对象"
                    />
                  </Field>
                  <Field title="运行模型">
                    <select name="model" defaultValue={a?.model_id}>
                      {available
                        .concat(
                          direct.filter(
                            (x) => !x.has_key && x.id === a?.model_id,
                          ),
                        )
                        .map((x) => (
                          <option value={x.id} key={x.id}>
                            {x.name} · {x.model}
                            {isOfficial(x) && !x.has_key && "（待填密钥）"}
                          </option>
                        ))}
                    </select>
                  </Field>
                  <Field title="系统提示词">
                    <textarea
                      rows={4}
                      maxLength={4000}
                      required
                      name="prompt"
                      defaultValue={a?.prompt}
                      placeholder="工作职责、约束和回复要求"
                    />
                  </Field>
                  <Field title="回复方式">
                    <select
                      name="output"
                      defaultValue={a?.output_mode || "text"}
                    >
                      <option value="text">模型作答</option>
                      <option value="quote">原文摘录（须关联知识库）</option>
                      <option value="forward">协作时原样转交结果</option>
                    </select>
                  </Field>
                  <label>
                    <input name="kb" type="checkbox" defaultChecked={a?.kb} />
                    关联课程共享知识库
                  </label>
                  <label>
                    <input
                      name="memory"
                      type="checkbox"
                      defaultChecked={a?.memory}
                    />
                    使用当前学生与该角色最近三次交互
                  </label>
                  <fieldset>
                    <legend>允许请求协助的角色</legend>
                    {general
                      .filter((x) => x.id !== pid)
                      .map((x) => (
                        <label key={x.id}>
                          <input
                            name="delegates"
                            type="checkbox"
                            value={x.id}
                            defaultChecked={a?.delegates.includes(x.id)}
                          />
                          {x.name}
                        </label>
                      ))}
                    {agents
                      .filter(
                        (x) =>
                          x.output_mode === "proof" &&
                          a?.delegates.includes(x.id),
                      )
                      .map((x) => (
                        <div key={x.id}>
                          <input type="hidden" name="delegates" value={x.id} />
                          <small>{x.name} · 仅限服务端授权的协作任务</small>
                        </div>
                      ))}
                  </fieldset>
                  <label>
                    <input
                      name="enabled"
                      type="checkbox"
                      defaultChecked={a?.enabled ?? true}
                    />
                    启用智能体
                  </label>
                </>
              )}
              {kind === "model" && official && (
                <OfficialSettings model={official} />
              )}
              {kind === "model" && !official && (
                <>
                  <Field title="配置名称">
                    <input
                      required
                      name="name"
                      defaultValue={m?.name}
                      placeholder="例如 校内推理服务"
                    />
                  </Field>
                  <Field title="接入方式">
                    <select
                      value={provider}
                      onChange={(e) => selectProvider(e.target.value)}
                    >
                      <option value="compatible">
                        兼容 Chat Completions 的非 GPT 接口
                      </option>
                      <option value="local">本地 · {modelName}</option>
                    </select>
                  </Field>
                  {provider === "compatible" && (
                    <>
                      <Field title="服务地址（自动追加 /chat/completions）">
                        <input
                          required
                          name="endpoint"
                          type="url"
                          defaultValue={m?.endpoint}
                          placeholder="https://example.org/v1"
                        />
                      </Field>
                      <Field title="模型标识">
                        <input
                          required
                          name="model"
                          defaultValue={
                            m?.provider === "compatible" ? m.model : ""
                          }
                          placeholder="供应商提供的模型名称"
                        />
                      </Field>
                      <Field title="API Key">
                        <input
                          name="key"
                          type="password"
                          autoComplete="new-password"
                          placeholder={
                            m?.has_key
                              ? "已配置，地址不变时留空保留"
                              : "按需填写，仅在服务端加密保存"
                          }
                        />
                      </Field>
                      {m?.has_key && (
                        <label>
                          <input name="clear" type="checkbox" />
                          清除已保存的密钥
                        </label>
                      )}
                      <small>
                        测试和调用会将任务内容发送至该服务，可能产生费用。仅配置可信地址。
                      </small>
                    </>
                  )}
                  <div className="pair">
                    <Field title="温度">
                      <input
                        type="number"
                        required
                        name="temp"
                        step=".01"
                        min={0}
                        max={2}
                        defaultValue={m?.temperature ?? 0.2}
                      />
                    </Field>
                    <Field title="最大输出 Token">
                      <input
                        type="number"
                        required
                        name="max"
                        min={1}
                        max={4096}
                        defaultValue={m?.max_tokens || 256}
                      />
                    </Field>
                  </div>
                  <Field title="失败时使用的备用模型">
                    <select name="fallback" defaultValue={m?.fallback || ""}>
                      <option value="">不使用</option>
                      {available
                        .concat(
                          direct.filter(
                            (x) => !x.has_key && x.id === m?.fallback,
                          ),
                        )
                        .filter((x) => x.id !== pid)
                        .map((x) => (
                          <option key={x.id} value={x.id}>
                            {x.name}
                          </option>
                        ))}
                    </select>
                  </Field>
                </>
              )}
              {kind === "probe" && (
                <>
                  {official ? (
                    <OfficialProbe model={official} />
                  ) : (
                    <>
                      <h3>{m?.name}</h3>
                      <Field title="测试问题">
                        <textarea
                          name="input"
                          rows={3}
                          required
                          defaultValue="13 加 8 等于多少？请只回答数字。"
                        />
                      </Field>
                    </>
                  )}
                  {result && (
                    <div className="answer">
                      <b>模型已响应</b>
                      <p>{result}</p>
                    </div>
                  )}
                </>
              )}
              {kind === "source" && (
                <>
                  <Field title="资料标题">
                    <input
                      name="title"
                      placeholder="留空使用文件名"
                      defaultValue={doc?.title}
                      maxLength={140}
                    />
                  </Field>
                  <Field title="起始页码">
                    <input
                      type="number"
                      name="first"
                      defaultValue={1}
                      min={1}
                      max={9999}
                      required
                    />
                  </Field>
                  <Field title="选择资料">
                    <input
                      type="file"
                      name="file"
                      accept=".pdf,.docx,.pptx,.md,.txt"
                      required
                    />
                  </Field>
                  <small>
                    最大 16 MB。PDF 和 PPTX 按页处理文字。Word、Markdown 和 TXT
                    作为纯文本处理。扫描件须先识别文字，数学公式请核对。
                    {doc ? "本次将替换原资料的全部片段。" : ""}
                  </small>
                </>
              )}
              {kind === "delete" && (
                <p>
                  确认移除《{doc?.title}
                  》和所有检索片段？历史任务保留当时的引文。
                </p>
              )}
              {kind === "preview" && (
                <>
                  <h3>{doc?.title}</h3>
                  {chunks(lookup)}
                </>
              )}
              {kind === "versions" && a?.output_mode === "proof" && (
                <div className="answer">
                  <b>数学证明智能体 · 受控协作</b>
                  <p>
                    主用 {findModel(a.model_id)?.name}，备用{" "}
                    {findModel("qwen-official")?.name}
                    。仅在主服务快速报错且符合接替条件，或教师要求独立补证时使用备用模型。
                  </p>
                  <p>
                    仅处理服务端授权的任务。普通调试不开放证明正文，生成结果须由教师核验。
                  </p>
                </div>
              )}
              {kind === "versions" &&
                versions.map((v) => (
                  <article className="chunk" key={v.revision}>
                    <b>
                      v{v.revision} · {fmt(v.created)}
                    </b>
                    <p>
                      {v.config.name} · {findModel(v.config.model_id)?.name}
                    </p>
                    <p>{v.config.prompt}</p>
                  </article>
                ))}
              {kind === "student" &&
                (result ? (
                  <div className="answer">
                    <b>学生代号已创建</b>
                    <p>个人记录查询凭据仅显示一次，请妥善保管。</p>
                    <code>{result}</code>
                  </div>
                ) : (
                  <>
                    <Field title="学生代号">
                      <input
                        required
                        name="alias"
                        placeholder="使用匿名代号，例如 S001"
                      />
                    </Field>
                    <Field title="课程">
                      <select name="course" required>
                        {s.courses.map((x) => (
                          <option value={x.id} key={x.id}>
                            {x.title}
                          </option>
                        ))}
                      </select>
                    </Field>
                  </>
                ))}
              {kind === "course" && (
                <Field title="课程名称">
                  <input required name="title" />
                </Field>
              )}
              {kind === "grade" && (
                <>
                  <Field title="分数（0 – 100）">
                    <input
                      type="number"
                      step=".1"
                      required
                      name="score"
                      min={0}
                      max={100}
                    />
                  </Field>
                  <Field title="评价依据">
                    <textarea rows={4} name="feedback" required />
                  </Field>
                  <small>每个主任务仅允许一条人工评价，保存前请核对。</small>
                </>
              )}
              {kind === "records" && record && (
                <>
                  <h3>{s.students.find((x) => x.id === pid)?.alias}</h3>
                  <b>人工评价</b>
                  {record.evaluations.map((x) => (
                    <div className="answer" key={x.task_id}>
                      {x.score} 分 · {x.feedback}
                    </div>
                  ))}
                  {!record.evaluations.length && <small>暂无评价</small>}
                  <b>交互记录</b>
                  {record.interactions.map((x) => (
                    <article key={x.task_id} className="chunk">
                      <b>{x.question}</b>
                      <p>{x.answer}</p>
                    </article>
                  ))}
                  {!record.interactions.length && <small>尚未发生交互</small>}
                </>
              )}
              {kind === "trace" &&
                tasks.map((t, i) => (
                  <div className="trace" key={t.task_id}>
                    <div className="actions">
                      <h3>
                        {i === 0 ? "任务接收" : "协作调用"} ·{" "}
                        {findAgent(t.receiver)?.name}
                      </h3>
                      <Badge value={t.status} />
                    </div>
                    <small>
                      v{t.revision} · {fmt(t.created)} ·{" "}
                      {t.finished
                        ? new Date(t.finished).getTime() -
                          new Date(t.created).getTime() +
                          " ms"
                        : "运行中"}
                    </small>
                    <code>{t.task_id}</code>
                    {t.warning && <div className="alert">{t.warning}</div>}
                    <b>输入</b>
                    <p>{t.input}</p>
                    <div className="answer">
                      <b>{t.error ? "错误原因" : "返回结果"}</b>
                      <p>{t.error || t.result || "等待返回…"}</p>
                    </div>
                    {!!t.citations.length && (
                      <details>
                        <summary>查看课程依据 · {t.citations.length}</summary>
                        {chunks(t.citations)}
                      </details>
                    )}
                    {t.student_id &&
                      !t.parent_task_id &&
                      t.status === "done" &&
                      (s.tasks.find((x) => x.task_id === t.task_id)?.score !=
                      null ? (
                        <small>此任务已评价</small>
                      ) : (
                        <button
                          type="button"
                          onClick={() => open("grade", pid)}
                        >
                          记录人工评价
                        </button>
                      ))}
                  </div>
                ))}
              {busy && <small>正在处理，请稍候…</small>}
              {!["preview", "records", "trace", "versions"].includes(
                kind || "",
              ) &&
                !(kind === "student" && result) &&
                !(kind === "probe" && official && result) && (
                  <button
                    className={"primary " + (kind === "delete" ? "danger" : "")}
                    disabled={busy}
                  >
                    {kind === "probe"
                      ? "发送测试"
                      : kind === "model" && official
                        ? "保存配置"
                        : kind === "delete"
                          ? "确认移除"
                          : kind === "source"
                            ? "保存并建立索引"
                            : "保存"}
                  </button>
                )}
            </form>
          </section>
        </div>
      )}
      {!!(note || error) && (
        <div role="status" className={"notice " + (error ? "err" : "")}>
          {error ? <CircleAlert /> : <CircleCheck />}
          {error || note}
          <button
            className="square"
            onClick={() => {
              fail("");
              say("");
            }}
          >
            <X />
          </button>
        </div>
      )}
      {busy && <div className="progress" />}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
