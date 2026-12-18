import { useState, useEffect, useRef, type ReactNode } from "react";
import {
  BookOpenCheck,
  BookText,
  Check,
  ChevronDown,
  CircleAlert,
  FileSearch,
  History,
  LockKeyhole,
  MessageSquareText,
  ScanSearch,
  Search,
  X,
} from "lucide-react";
import { api, fmt, openMaterials } from "./api";
import { MaterialStudio } from "./MaterialStudio";
import "./course.css";

type Version = {
  id: number;
  course: string;
  course_title: string;
  title: string;
  revision: number;
  first: number;
  last: number;
  digest: string;
  state: "draft" | "live" | "superseded" | "withdrawn";
  origin: { chapter: string; section: string };
};
type Row = {
  code: string;
  topic: string;
  kind: string;
  title: string;
  page: number;
  verification: string;
  disputed: boolean;
  hints: number;
  hints_allowed: boolean;
};
type Outline = {
  entries: Row[];
  events: {
    note: string;
    actor: string;
    action: string;
    created: string;
    codes: string[];
  }[];
  derivative: { revision: number; title: string } | null;
};
type Item = Omit<Row, "hints"> & {
  body: string;
  hints: string[];
  prior: string[];
  basis: string[];
  shorthand: string;
  formulas: string[];
  path: string;
};
type Ref = {
  title: string;
  code: string;
  page: number;
  raw: string;
  locator: string;
  revision: number;
};
type Result = {
  status: string;
  root?: string;
  match?: string;
  message?: string;
  items: Item[];
  citations: Ref[];
  issues?: { id: number; code: string; note: string }[];
};
type Page = { label: string; raw: string; image?: string };
const state = {
  draft: "未发布",
  live: "已发布",
  superseded: "历史版本",
  withdrawn: "已撤回",
};
const actions: Record<string, string> = {
  import: "导入原件",
  verify: "记录人工核验",
  publish: "发布到课堂",
  withdraw: "撤回版本",
  flag: "标记疑点",
  resolve: "处理疑点",
  recheck: "重新核验",
};
const path = "/course-library";
const questions = [
  "为什么 q 能整除 P？",
  "为什么 q 能整除 N？",
  "为什么能取到素因子 q？",
  "为什么能整除两个数的差？",
];
const errorText = (e: unknown) => (e as Error).message || "读取失败，请重试。";

export function CourseLibrary({
  children,
  enabled,
  sourceCount,
  refresh,
}: {
  children: ReactNode;
  enabled: boolean;
  sourceCount: number;
  refresh: () => Promise<void>;
}) {
  const [versions, setVersions] = useState<Version[]>([]),
    [version, pick] = useState(0),
    [other, setOther] = useState(false),
    [studio, setStudio] = useState(openMaterials),
    [err, fail] = useState("");
  const load = async () => {
    if (!enabled) return;
    try {
      setVersions(await api<Version[]>(path));
      fail("");
    } catch (e) {
      fail(errorText(e));
    }
  };
  useEffect(() => {
    void load();
  }, [enabled, sourceCount]);
  const v =
    versions.find((x) => x.id === version) ??
    versions.find((x) => x.first === 10 && x.last === 15) ??
    versions[0];
  return (
    <>
      {err && (
        <div className="alert" role="alert">
          {err} <button onClick={load}>重新加载</button>
        </div>
      )}
      {enabled && (
        <div className="kb-tabs">
          {v && (
            <button
              aria-pressed={!other && !studio}
              onClick={() => {
                setOther(false);
                setStudio(false);
              }}
            >
              <BookOpenCheck />
              课件与核验
            </button>
          )}
          <button aria-pressed={studio} onClick={() => setStudio(true)}>
            <BookText />
            整章导入与复核
          </button>
          <button
            aria-pressed={!studio && (other || !v)}
            onClick={() => {
              setOther(true);
              setStudio(false);
            }}
          >
            普通资料与摘编 · {sourceCount}
          </button>
          {versions.length > 1 && !other && !studio && v && (
            <select
              aria-label="课件版本"
              value={v.id}
              onChange={(e) => pick(Number(e.target.value))}
            >
              {versions.map((x) => (
                <option value={x.id} key={x.id}>
                  {x.course_title} · {x.title} · v{x.revision} ·{" "}
                  {state[x.state]}
                </option>
              ))}
            </select>
          )}
        </div>
      )}
      {studio ? (
        <MaterialStudio onUpdate={load} />
      ) : v && !other ? (
        <Reader
          key={v.id}
          v={v}
          refresh={async () => {
            await load();
            await refresh();
          }}
        />
      ) : (
        <>
          {v && (
            <small>
              普通导入资料供工作台调试使用，摘编不重复计入已核验的课堂依据。
            </small>
          )}
          {children}
        </>
      )}
    </>
  );
}

function Reader({ v, refresh }: { v: Version; refresh: () => Promise<void> }) {
  const base = path + "/" + v.id;
  const [outline, setOutline] = useState<Outline>(),
    [result, set] = useState<Result>();
  const [input, edit] = useState(questions[0]),
    [original, source] = useState(false),
    [topic, filter] = useState("");
  const [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [lookup, last] = useState({
      node: "",
      query: questions[0],
      original: false,
      topic: "",
    });
  const [preview, show] = useState<Page>(),
    [decision, choose] = useState<{ action: string; issue?: number }>();
  const [actionError, reject] = useState("");
  const [expanded, expand] = useState(false);
  const modal = useRef<HTMLDialogElement>(null);
  const sequence = useRef(0);
  const selected = result?.items[0],
    entries = outline?.entries ?? [];
  const groups = [...new Set(entries.map((x) => x.topic))];
  const count = entries.filter(
    (x) => x.verification === "已人工核验" || x.verification === "已形式化验证",
  ).length;
  const withdrawn = v.state === "withdrawn";
  const ready =
    count === entries.length && !!count && !entries.some((x) => x.disputed);
  const byCode = (key: string) => entries.find((x) => x.code === key);
  const search = async (args: typeof lookup, update = false) => {
    const turn = ++sequence.current;
    wait(true);
    fail("");
    set(undefined);
    try {
      if (update) {
        const info = await api<Outline>(base);
        if (sequence.current !== turn) return;
        setOutline(info);
      }
      const data = await api<Result>(base + "/search", args);
      if (sequence.current === turn) {
        set(data);
        last(args);
      }
    } catch (e) {
      if (sequence.current === turn) fail(errorText(e));
    } finally {
      if (sequence.current === turn) wait(false);
    }
  };
  useEffect(() => {
    void search(lookup, true);
    return () => {
      sequence.current++;
    };
  }, [v.id]);
  useEffect(() => {
    if (decision || preview) modal.current?.showModal();
  }, [decision, preview]);
  const select = (code: string) => {
    expand(false);
    const t = byCode(code)?.topic ?? "";
    filter(t);
    source(false);
    edit("");
    void search({ node: code, query: "", topic: t, original: false });
  };
  const quick = (q: string) => {
    edit(q);
    filter("");
    source(false);
    void search({ query: q, topic: "", node: "", original: false });
  };
  const close = () => {
    modal.current?.close();
    show(undefined);
    choose(undefined);
    reject("");
  };
  const page = async (n: number) => {
    try {
      show(await api<Page>(base + "/page/" + n));
    } catch (e) {
      fail(errorText(e));
    }
  };
  const decide = async (form: HTMLFormElement) => {
    if (!decision) return;
    const f = new FormData(form),
      action = decision.action;
    const batch = entries.filter((x) => x.topic === selected?.topic);
    const codes =
      (action === "verify" || action === "flag") && selected
        ? f.has("batch")
          ? batch.map((x) => x.code)
          : [selected.code]
        : [];
    wait(true);
    reject("");
    try {
      await api(base + "/review", {
        action,
        codes,
        note: f.get("note"),
        allow_hints: f.has("hints"),
        confirmed: f.has("confirmed"),
        issue: decision.issue,
      });
      close();
      await refresh();
      await search(lookup, true);
    } catch (e) {
      reject(errorText(e));
    } finally {
      wait(false);
    }
  };
  const readOnly = withdrawn || v.state === "superseded";
  return (
    <div className="kb">
      <section className="kb-search">
        <div className="kb-label">
          <BookText />
          <strong>{v.origin.chapter}</strong>
          <span>{v.origin.section}</span>
          <small>
            第 {v.first}–{v.last} 页 · v{v.revision}
          </small>
          <b className={"kb-tag " + v.state}>{state[v.state]}</b>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void search({ query: input, node: "", topic, original });
          }}
        >
          <select
            aria-label="检索范围"
            value={topic}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">全部知识点</option>
            {groups.map((g) => (
              <option key={g}>{g}</option>
            ))}
          </select>
          <input
            aria-label="课件检索内容"
            required
            maxLength={500}
            value={input}
            onChange={(e) => edit(e.target.value)}
            placeholder="输入概念、问题或公式，如 q∣P"
          />
          <label>
            <input
              type="checkbox"
              checked={original}
              onChange={(e) => source(e.target.checked)}
            />
            只看原文
          </label>
          <button disabled={busy || withdrawn} className="primary">
            <Search />
            检索
          </button>
        </form>
        <div className="kb-quick">
          <small>试一试</small>
          {["q∣P", "q∣N", "素因子", "整除差"].map((label, i) => (
            <button
              key={label}
              disabled={busy || withdrawn}
              onClick={() => quick(questions[i])}
            >
              {label}
            </button>
          ))}
          <small>本地向量 + 关键词</small>
        </div>
      </section>
      {error && (
        <div role="alert" className="alert">
          {error} <button onClick={() => search(lookup, true)}>重试</button>
        </div>
      )}
      <div className="kb-grid">
        <section className={"kb-index" + (expanded ? " expanded" : "")}>
          <div className="heading">
            <h2>知识点目录</h2>
            <small>
              {groups.length} 个知识点 · {entries.length} 条
            </small>
            <button
              className="plain kb-expand"
              aria-expanded={expanded}
              onClick={() => expand(!expanded)}
            >
              {expanded ? "收起" : "展开"}
              <ChevronDown />
            </button>
          </div>
          <div className="kb-progress">
            <div>
              <span>人工核验</span>
              <span>
                {count} / {entries.length}
              </span>
            </div>
            <progress value={count} max={entries.length || 1} />
          </div>
          {groups.map((g) => {
            const subset = entries.filter((x) => x.topic === g);
            return (
              <details key={g} open={byCode(result?.root || "")?.topic === g}>
                <summary>
                  <ChevronDown />
                  {g}
                  <small>{subset.length}</small>
                </summary>
                {subset.map((x) => (
                  <button
                    key={x.code}
                    disabled={withdrawn || busy}
                    aria-current={x.code === result?.root}
                    onClick={() => select(x.code)}
                  >
                    <span>{x.kind === "证明步骤" ? x.code : x.page}</span>
                    {x.title}
                    {x.disputed ? (
                      <CircleAlert />
                    ) : x.verification === "已人工核验" ? (
                      <Check />
                    ) : null}
                  </button>
                ))}
              </details>
            );
          })}
          <div className="kb-foot">
            <small>{v.course_title}</small>
            <small>课件指纹 · {v.digest.slice(0, 12)}</small>
            {outline?.derivative && (
              <small>
                关联摘编 v{outline.derivative.revision} · 同源，不重复计证
              </small>
            )}
          </div>
        </section>
        <div className="kb-content">
          <section aria-live="polite" aria-busy={busy}>
            {busy ? (
              <p className="kb-pad">正在核对课件…</p>
            ) : result?.message ? (
              <div className="kb-pad">
                <p>{result.message}</p>
              </div>
            ) : null}
            {selected && (
              <>
                <div className="kb-card">
                  <div className="kb-label">
                    <b className="kb-tag">
                      {selected.kind}
                      {selected.kind === "证明步骤" ? " " + selected.code : ""}
                    </b>
                    <small>
                      {selected.path || selected.topic} · {result?.match}
                    </small>
                    <b
                      className={
                        "kb-tag " +
                        (selected.disputed
                          ? "danger"
                          : selected.verification === "待核验"
                            ? "draft"
                            : "live")
                      }
                    >
                      {selected.disputed
                        ? "有待处理的疑点"
                        : selected.verification}
                    </b>
                  </div>
                  <h2>{selected.title}</h2>
                  {selected.formulas.some((f) => f.includes("⋯")) && (
                    <div className="kb-formula">
                      <small>公式整理</small>
                      <span>
                        {selected.formulas.find((f) => f.includes("⋯"))}
                      </span>
                    </div>
                  )}
                  <div className="kb-statement">{selected.body}</div>
                  <small>
                    教学整理{selected.shorthand && " · " + selected.shorthand}
                  </small>
                  {result && result.items.length > 1 && (
                    <div className="kb-links">
                      <strong>直接依据</strong>
                      {result.items.slice(1).map((x) => (
                        <button
                          key={x.code}
                          title="查看这条依据"
                          onClick={() => select(x.code)}
                        >
                          {x.kind === "证明步骤" ? x.code + " · " : ""}
                          {x.title}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </>
            )}
            {!!result?.citations.length && (
              <div className="kb-refs">
                <div className="kb-label">
                  <FileSearch />
                  <h3>课件原文</h3>
                  <small>文字提取可能丢失上下标，请对照原页</small>
                </div>
                {result.citations.map((r, i) => (
                  <div key={i} className="kb-quote chunk">
                    <div>
                      <b>第 {r.page} 页</b>
                      <span>{r.locator}</span>
                      <button className="plain" onClick={() => page(r.page)}>
                        <ScanSearch />
                        查看原页
                      </button>
                    </div>
                    <p>{r.raw}</p>
                  </div>
                ))}
                <small>
                  {v.title} · v{v.revision} · {result.citations.length} 处定位
                </small>
              </div>
            )}
            {selected && (
              <>
                {!!selected.hints.length && (
                  <details className="kb-hints" key={selected.code}>
                    <summary>
                      <MessageSquareText />
                      分层提示 · {selected.hints.length} 级
                      <small>
                        {selected.hints_allowed ? "已准许随版本发布" : "未开放"}
                      </small>
                      <ChevronDown />
                    </summary>
                    <ol>
                      {selected.hints.map((h) => (
                        <li key={h}>{h}</li>
                      ))}
                    </ol>
                    <small>仅在导学时按级给出一句。前测、后测均关闭。</small>
                  </details>
                )}
                <div className="kb-review">
                  {result?.issues?.map((issue) => (
                    <div className="kb-alert" key={issue.id}>
                      <strong>{byCode(issue.code)?.title}</strong> ·{" "}
                      {issue.note}
                      <button
                        className="plain"
                        onClick={() =>
                          choose({ action: "resolve", issue: issue.id })
                        }
                      >
                        处理疑点
                      </button>
                    </div>
                  ))}
                  <div className="kb-label">
                    <small>
                      <LockKeyhole />
                      仅供本机审核
                    </small>
                    <button onClick={() => choose({ action: "flag" })}>
                      标记疑点
                    </button>
                    {!readOnly && (
                      <button
                        className="primary"
                        disabled={selected.disputed}
                        onClick={() => choose({ action: "verify" })}
                      >
                        核验条目
                      </button>
                    )}
                  </div>
                </div>
              </>
            )}
          </section>
          <section className="kb-log">
            <div className="heading">
              <History />
              <h2>版本记录</h2>
              {v.state === "draft" && (
                <button
                  disabled={!ready || busy}
                  onClick={() => choose({ action: "publish" })}
                >
                  发布到课堂
                </button>
              )}
              {!withdrawn && (
                <button
                  disabled={busy}
                  className="plain"
                  onClick={() => choose({ action: "withdraw" })}
                >
                  撤回版本
                </button>
              )}
            </div>
            <div className="kb-pad">
              {v.state === "draft" && (
                <small>
                  全部条目经人工核验且无未处理疑点后，可单独确认发布。
                </small>
              )}
              {outline?.events.map((x, i) => (
                <p key={i}>
                  {fmt(x.created)} · {x.actor} · {actions[x.action]}{" "}
                  {x.codes?.join("、")}
                  {x.note && " · " + x.note}
                </p>
              ))}
            </div>
          </section>
        </div>
      </div>
      {(preview || decision) && (
        <dialog
          ref={modal}
          onCancel={(e) => {
            e.preventDefault();
            if (!busy) close();
          }}
          className={preview ? "kb-page" : "kb-choice"}
        >
          <div className="heading">
            <h2>
              {preview
                ? v.title + " · " + preview.label
                : actions[decision!.action]}
            </h2>
            <button
              disabled={busy}
              className="square"
              aria-label="关闭"
              onClick={close}
            >
              <X />
            </button>
          </div>
          {preview &&
            (preview.image ? (
              <img
                alt={"课件原页 " + preview.label}
                src={"data:image/png;base64," + preview.image}
              />
            ) : (
              <pre>{preview.raw}</pre>
            ))}
          {decision && (
            <form
              className="kb-pad"
              onSubmit={(e) => {
                e.preventDefault();
                void decide(e.currentTarget);
              }}
            >
              {decision.action === "verify" && selected ? (
                <>
                  <strong>
                    {selected.topic} / {selected.title}
                  </strong>
                  <label>
                    <input name="batch" type="checkbox" />
                    同时核验本知识点全部{" "}
                    {
                      entries.filter((x) => x.topic === selected.topic).length
                    }{" "}
                    条，覆盖其提示授权
                  </label>
                  <label>
                    <input
                      name="hints"
                      type="checkbox"
                      defaultChecked={selected.hints_allowed}
                    />
                    准许随版本发布所选条目的分层提示
                  </label>
                </>
              ) : null}
              {decision.action === "publish" && (
                <p>
                  将 v{v.revision} 作为新任务的课堂依据。仅开放明确准许的提示。
                </p>
              )}
              {decision.action === "withdraw" && (
                <p>
                  撤回后停止引用本版依据和提示，保留历史记录。该版本无法再次发布。
                </p>
              )}
              {decision.action === "flag" && (
                <p>记录「{selected?.title}」的疑点并暂停使用相关步骤和提示。</p>
              )}
              {decision.action === "resolve" && (
                <p>
                  若核对后可继续使用原内容，请记录理由。需修改原文时请保留疑点并另建版本。
                </p>
              )}
              <label>
                审核意见
                <textarea
                  name="note"
                  rows={3}
                  required
                  maxLength={500}
                  placeholder="写明核对依据，请勿输入个人信息"
                />
              </label>
              <label>
                <input required name="confirmed" type="checkbox" />
                {decision.action === "verify"
                  ? "已逐项核对所选内容、原页和提示，并取得教师确认"
                  : "已确认操作及影响范围"}
              </label>
              {actionError && (
                <div role="alert" className="kb-alert">
                  {actionError}
                </div>
              )}
              <button
                className={
                  decision.action === "withdraw" ? "primary danger" : "primary"
                }
                disabled={busy}
              >
                确认{actions[decision.action]}
              </button>
            </form>
          )}
        </dialog>
      )}
    </div>
  );
}
