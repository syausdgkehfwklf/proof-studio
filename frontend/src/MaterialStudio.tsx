import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CloudUpload,
  FileText,
  ScanLine,
  ShieldCheck,
  RotateCcw,
  PencilLine,
  X,
  BookOpen,
  AlertCircle,
  Search,
} from "lucide-react";
import { api } from "./api";
import "./materials.css";

type Source = {
  id: number;
  material: string;
  filename: string;
  done: number;
  page_count: number;
  latest_version: number;
  revision: number;
  state: string;
  parser: string;
};
type Page = {
  number: number;
  title: string;
  section: string;
  role: string;
  status: string;
  issues: string[];
  check?: string;
  attempts: number;
  changed: boolean;
};
type Line = {
  text: string;
  display: string;
  box: number[];
  start: number;
  end: number;
  formula: boolean;
};
type View = {
  raw: string;
  image: string;
  detail: {
    blocks: Line[];
    objects: { kind: string; box: number[]; cells?: string[][] }[];
    mode: string;
  };
  history: {
    attempt: number;
    status: string;
    detail: { mode: string; issues: string[] };
  }[];
};
type Item = {
  code: string;
  kind: string;
  title: string;
  body: string;
  basis: string[];
  formulas: string[];
  hints: string[];
  shorthand: string;
  verification: string;
  released: boolean;
  blocked: boolean;
  refs: { page: number; start: number; end: number; raw: string }[];
};
type Task = {
  code: string;
  reason: string;
  status: string;
  attempts: number;
  reused_from: number;
  graph?: {
    gaps: string[];
    pitfalls: string[];
    nodes: {
      id: string;
      page: number;
      text: string;
      role: string;
      hint: string;
      depends: string[];
      evidence?: string[];
      start: number;
      end: number;
    }[];
  };
};
type Detail = Source & {
  pages: Page[];
  entries: Item[];
  tasks: Task[];
  dirty: boolean;
};
const path = "/materials";
const modes = [
  ["hybrid", "混合识别"],
  ["native", "原生文字"],
  ["ocr", "图像 OCR"],
];
const options = modes.map(([id, label]) => (
  <option key={id} value={id}>
    {label}
  </option>
));
const state: Record<string, string> = {
  draft: "未发布",
  live: "已按范围发布",
  withdrawn: "已撤回",
  superseded: "历史版本",
};
const pickPages = (x: Item) =>
  [...new Set(x.refs.map((r) => r.page))].join("、");
const msg = (e: unknown) => (e as Error).message || "操作未完成，请检查服务";
const split = (s: string) =>
  s
    .split("\n")
    .map((x) => x.trim())
    .filter(Boolean);
const rect = (b: number[]) => ({
  left: b[0] * 100 + "%",
  top: b[1] * 100 + "%",
  width: (b[2] - b[0]) * 100 + "%",
  height: (b[3] - b[1]) * 100 + "%",
});
const intersects = (b: Line, a: { start: number; end: number }) =>
  b.end > a.start && b.start < a.end;

export function MaterialStudio({
  onUpdate,
}: {
  onUpdate: () => Promise<void>;
}) {
  const [sources, setSources] = useState<Source[]>([]),
    [detail, setDetail] = useState<Detail>(),
    [view, setView] = useState<View>();
  const [n, go] = useState(1),
    [code, pick] = useState(""),
    [needle, search] = useState(""),
    [mode, selectMode] = useState("hybrid");
  const [err, fail] = useState(""),
    [busy, wait] = useState(""),
    [ok, say] = useState("");
  const [form, showForm] = useState(false),
    [edit, setEdit] = useState(false),
    [subset, select] = useState<string[]>([]),
    [note, write] = useState(""),
    [panel, setPanel] = useState(false);
  const [focus, highlight] = useState<{ start: number; end: number }>(),
    [zoom, enlarge] = useState(false);
  const [proof, approved] = useState(false),
    [hints, allow] = useState(false);
  const preview = useRef<HTMLDialogElement>(null);
  const ref = useRef(0);
  const page = detail?.pages.find((p) => p.number === n);
  const current =
    detail?.entries.filter((e) => e.refs.some((r) => r.page === n)) || [];
  const item = current.find((e) => e.code === code) || current[0];
  const task = detail?.tasks.find((t) => t.code === item?.code);
  const version = detail?.latest_version,
    base = path + "/" + detail?.id,
    ver = path + "/versions/" + version;
  const risks =
    detail?.pages.filter(
      (p) => !p.check && (p.issues.length > 0 || p.status === "failed"),
    ) || [];
  const errors = detail?.tasks.filter((t) => t.status === "failed") || [];
  const sectionLabel = (s: string) => s.replace(/^Section(\d+)/i, "第 $1 节");
  const sections =
    detail?.pages.filter(
      (p, i, a) =>
        p.section && a.findIndex((v) => v.section === p.section) === i,
    ) || [];
  const sectionEntries =
    detail?.entries.filter((e) =>
      e.refs.some((r) => detail.pages[r.page - 1]?.section === page?.section),
    ) || [];
  const open = (num: number, key = "") => {
    go(num);
    pick(key);
    setEdit(false);
    highlight(undefined);
    write("");
    approved(false);
    allow(false);
  };
  const reload = async (id?: number, reset = false) => {
    const token = ++ref.current;
    const list = await api<Source[]>(path);
    if (token !== ref.current) return;
    setSources(list);
    const src = id || list[0]?.id;
    if (!src) {
      showForm(true);
      return;
    }
    const data = await api<Detail>(path + "/" + src);
    if (token !== ref.current) return;
    setDetail(data);
    if (reset) {
      open(data.entries[0]?.refs[0]?.page || 1);
      select([]);
      search("");
      setPanel(false);
    }
  };
  useEffect(() => {
    void reload(undefined, true).catch((e) => fail(msg(e)));
  }, []);
  useEffect(() => {
    let done = false;
    setView(undefined);
    if (page)
      api<View>(base + "/pages/" + n)
        .then((p) => {
          if (!done) {
            setView(p);
            selectMode(p.detail.mode);
          }
        })
        .catch((e) => {
          if (!done) fail(msg(e));
        });
    return () => {
      done = true;
    };
  }, [page, base, n]);
  useEffect(() => {
    if (zoom) preview.current?.showModal();
  }, [zoom]);
  const work = async (
    label: string,
    fn: () => Promise<void>,
    id = detail?.id,
  ) => {
    fail("");
    say("");
    wait(label);
    try {
      await fn();
      if (id) await reload(id);
      await onUpdate();
      say("处理完成");
    } catch (e) {
      fail(msg(e));
      if (id) await reload(id).catch(() => {});
    } finally {
      wait("");
    }
  };
  const run = async (id: number) => {
    const url = path + "/" + id;
    wait("正在逐页提取原文与公式");
    await api(url + "/parse", {});
    await reload(id);
    wait("正在组织知识点、建立索引并分析证明");
    await api(url + "/generate", {});
  };
  const mark = (key: string) =>
    select((xs) =>
      xs.includes(key) ? xs.filter((k) => k !== key) : [...xs, key],
    );
  const includePrior = () => {
    const set = new Set(subset);
    set.forEach((k) =>
      detail?.entries
        .find((x) => x.code === k)
        ?.basis.forEach((b) => set.add(b)),
    );
    select([...set]);
  };
  const disallow = detail?.state !== "draft" || !!detail?.dirty || !!busy;
  const review = (action: string) => {
    if (
      !window.confirm(
        action === "publish"
          ? "确认用选中的 " +
              subset.length +
              " 条内容替换本资料的课堂范围？未选内容将不再对新课堂开放。"
          : "已对照原课件核对选中的 " +
              subset.length +
              " 条内容，并确认审核意见？",
      )
    )
      return;
    void work("正在记录复核结果", async () => {
      await api("/course-library/" + version + "/review", {
        action,
        codes: subset,
        confirmed: true,
        confirm_proof: proof,
        note,
        allow_hints: hints,
      });
      write("");
      approved(false);
      allow(false);
      if (action === "publish") select([]);
    });
  };
  const image = view?.image && (
    <div className="ms-image">
      <img alt={"课件原页 " + n} src={"data:image/png;base64," + view.image} />
      {view.detail.blocks.map((b, i) =>
        (
          focus
            ? intersects(b, focus)
            : item?.refs.some((a) => a.page === n && intersects(b, a))
        ) ? (
          <span key={i} style={rect(b.box)} />
        ) : null,
      )}
    </div>
  );
  return (
    <div className="ms">
      <div className="ms-head">
        <div>
          <small>课程知识库 · 本机处理</small>
          {sources.length ? (
            <select
              aria-label="选择整章课件"
              disabled={!!busy}
              value={detail?.id || ""}
              onChange={(e) => {
                fail("");
                void reload(+e.target.value, true).catch((e) => fail(msg(e)));
              }}
            >
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.filename} · {s.material} ·{" "}
                  {s.revision ? "v" + s.revision : "待建库"}
                </option>
              ))}
            </select>
          ) : (
            <h2>整章导入与复核</h2>
          )}
        </div>
        <div className="ms-row">
          {detail?.latest_version && (
            <span className="ms-tag">{state[detail.state]}</span>
          )}
          <button onClick={() => showForm(!form)}>
            <CloudUpload />
            导入课件
          </button>
          {version && (
            <button className="primary" onClick={() => setPanel(!panel)}>
              <ShieldCheck />
              复核与发布 {subset.length || ""}
            </button>
          )}
        </div>
      </div>
      {form && (
        <form
          className="ms-box ms-import"
          onSubmit={(e) => {
            e.preventDefault();
            const data = new FormData(e.currentTarget);
            void work(
              "正在保存原件并检查格式",
              async () => {
                const src = await api<{ id: number }>(path, data);
                showForm(false);
                await reload(src.id, true);
                try {
                  await run(src.id);
                } finally {
                  await reload(src.id, true);
                }
              },
              0,
            );
          }}
        >
          <label>
            选择 PDF、PPT 或 PPTX
            <input type="file" name="file" accept=".pdf,.ppt,.pptx" required />
          </label>
          <label>
            资料编号
            <input
              name="material"
              required
              maxLength={63}
              pattern="[A-Za-z0-9][A-Za-z0-9_\-]*"
              placeholder="例如 chapter-02"
            />
          </label>
          <label>
            本机解析方式<select name="parser">{options}</select>
          </label>
          <button className="primary" disabled={!!busy}>
            导入并生成草稿
          </button>
          <small>
            单份不超过 64 MB、300
            页。更新课件时沿用原编号，重复文件沿用已有版本。图像识别结果须对照原件。
          </small>
        </form>
      )}
      {(busy || err || ok) && (
        <div className={err ? "ms-alert" : "ms-info"} role="status">
          {busy || err || ok}
          {busy && "，可在处理完成后继续复核。"}
          {!busy && (
            <button
              className="plain"
              onClick={() => {
                say("");
                fail("");
              }}
            >
              关闭
            </button>
          )}
        </div>
      )}
      {detail && (
        <>
          <div className="ms-summary">
            <span>
              <b>
                {detail.pages.length} / {detail.page_count}
              </b>{" "}
              页已记录
            </span>
            <span>
              <b>{detail.entries.length}</b> 条课程内容
            </span>
            <span>
              <b>
                {detail.tasks.length - errors.length} / {detail.tasks.length}
              </b>{" "}
              份证明分析
            </span>
            <button
              className="plain"
              disabled={!risks.length}
              onClick={() =>
                open((risks.find((p) => p.number > n) || risks[0]).number)
              }
            >
              <AlertCircle />
              {risks.length} 页需处理
            </button>
            {errors.length > 0 && (
              <button
                onClick={() => {
                  const x = detail.entries.find(
                    (e) => e.code === errors[0].code,
                  );
                  if (x) open(x.refs[0].page, x.code);
                }}
              >
                {errors.length} 个失败任务
              </button>
            )}
            {(!version || detail.dirty) && (
              <button
                disabled={!!busy}
                className="primary"
                onClick={() =>
                  void work("继续处理", async () => {
                    await run(detail.id);
                    select([]);
                  })
                }
              >
                {version ? "更新草稿" : "继续建库"}
              </button>
            )}
          </div>
          {panel && (
            <section className="ms-box ms-publish">
              <div className="ms-row">
                <h3>选择本次课堂范围 · {subset.length} 条</h3>
                <button
                  disabled={!current.length}
                  onClick={() => select(current.map((x) => x.code))}
                >
                  本页
                </button>
                <button
                  disabled={!page?.section}
                  onClick={() => select(sectionEntries.map((x) => x.code))}
                >
                  本节
                </button>
                <button
                  onClick={() => select(detail.entries.map((x) => x.code))}
                >
                  整章
                </button>
                <button onClick={includePrior} disabled={!subset.length}>
                  补齐先修
                </button>
                <button onClick={() => select([])}>清空</button>
                <button
                  className="square"
                  aria-label="关闭审核"
                  onClick={() => setPanel(false)}
                >
                  <X />
                </button>
              </div>
              <div className="ms-list">
                {detail.entries.map((x) => (
                  <label key={x.code}>
                    <input
                      type="checkbox"
                      checked={subset.includes(x.code)}
                      onChange={() => mark(x.code)}
                    />
                    <button
                      className="plain"
                      onClick={() => open(x.refs[0].page, x.code)}
                    >
                      第 {pickPages(x)} 页 · {x.title}
                    </button>
                    <small>
                      {x.kind} ·{" "}
                      {x.blocked
                        ? "有疑点"
                        : x.released
                          ? "已发布"
                          : x.verification}
                    </small>
                  </label>
                ))}
              </div>
              <textarea
                aria-label="审核意见"
                placeholder="记录核对依据、缺步处理或发布范围说明"
                value={note}
                onChange={(e) => write(e.target.value)}
              />
              <div className="ms-row">
                <label>
                  <input
                    type="checkbox"
                    checked={proof}
                    onChange={(e) => approved(e.target.checked)}
                  />
                  已审核所选证明和缺步
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={hints}
                    onChange={(e) => allow(e.target.checked)}
                  />
                  允许分层提示
                </label>
                <button
                  disabled={disallow || !note.trim() || !subset.length}
                  onClick={() => review("verify")}
                >
                  <Check />
                  核验选中项
                </button>
                <button
                  className="primary"
                  disabled={disallow || !note.trim() || !subset.length}
                  onClick={() => review("publish")}
                >
                  发布选中范围
                </button>
              </div>
              <small>
                发布会以当前选择替换该资料的课堂范围。需要核验所有选中条目和依赖。历史版本、撤回及疑点管理可在“课件与核验”中查看。
              </small>
            </section>
          )}
          {sections.length > 0 && (
            <div className="ms-chapters" aria-label="章节导航">
              {sections.map((s) => (
                <button
                  key={s.number}
                  aria-pressed={page?.section === s.section}
                  onClick={() => {
                    const anchor = detail.entries.find(
                      (e) =>
                        detail.pages[e.refs[0].page - 1]?.section === s.section,
                    );
                    open(anchor?.refs[0].page || s.number, anchor?.code);
                  }}
                >
                  {sectionLabel(s.section).replace(/^第 (\d+) 节 · /, "$1　")}
                </button>
              ))}
            </div>
          )}
          <div className="ms-grid">
            <div className="ms-box ms-source">
              <div className="ms-row">
                <button
                  className="square"
                  aria-label="上一页"
                  disabled={n < 2}
                  onClick={() => open(n - 1)}
                >
                  <ArrowLeft />
                </button>
                <select
                  aria-label="课件页码"
                  value={n}
                  onChange={(e) => open(+e.target.value)}
                >
                  {detail.pages.map((p) => (
                    <option value={p.number} key={p.number}>
                      {p.number} / {detail.page_count}　{p.title || p.role}
                      {!p.check && p.issues.length ? " · 待处理" : ""}
                    </option>
                  ))}
                </select>
                <button
                  className="square"
                  aria-label="下一页"
                  disabled={n >= detail.pages.length}
                  onClick={() => open(n + 1)}
                >
                  <ArrowRight />
                </button>
                <button
                  className="plain"
                  disabled={!image}
                  onClick={() => enlarge(true)}
                >
                  放大原页
                </button>
              </div>
              <small>
                {sectionLabel(page?.section || page?.role || "原页对照")} ·{" "}
                {view?.detail.blocks.filter((x) => x.formula).length || 0}{" "}
                行含数学符号
              </small>
              {image || (
                <div className="ms-empty">
                  {page?.status === "failed"
                    ? "本页解析失败，请重试"
                    : "等待原页图像"}
                </div>
              )}
              {zoom && (
                <dialog ref={preview} onClose={() => enlarge(false)}>
                  <button onClick={() => preview.current?.close()}>
                    <X />
                    关闭
                  </button>
                  {image}
                </dialog>
              )}
              {page?.issues.length ? (
                <div className={page.check ? "ms-info" : "ms-alert"}>
                  {page.issues.join("。")}
                  {page.check ? (
                    " · 已处理，" + page.check
                  ) : (
                    <button
                      className="plain"
                      disabled={disallow || page.status === "failed"}
                      onClick={() => {
                        const note = window.prompt(
                          "请确认已对照原页核对异常，记录具体处理结果。修改公式请先保存为新版。",
                        );
                        if (note?.trim())
                          void work("保存页面复核", async () => {
                            await api(ver + "/pages/" + n + "/confirm", {
                              confirmed: true,
                              note,
                            });
                          });
                      }}
                    >
                      记录处理结果
                    </button>
                  )}
                </div>
              ) : null}
              <details>
                <summary>识别明细与重试 · 第 {page?.attempts || 0} 次</summary>
                <div className="ms-row">
                  <select
                    aria-label="重试模式"
                    value={mode}
                    onChange={(e) => selectMode(e.target.value)}
                  >
                    {options}
                  </select>
                  <button
                    disabled={!!busy}
                    onClick={() =>
                      void work("重新识别第 " + n + " 页", async () => {
                        await api(
                          base + "/pages/" + n + "/retry?mode=" + mode,
                          {},
                        );
                      })
                    }
                  >
                    <RotateCcw />
                    仅重试本页
                  </button>
                </div>
                {view?.history.map((x) => (
                  <small key={x.attempt}>
                    第 {x.attempt} 次 · {x.detail.mode} ·{" "}
                    {x.detail.issues.join("、") || "已识别"}
                  </small>
                ))}
                <div className="ms-lines">
                  {view?.detail.blocks.map((b, i) => (
                    <button key={i} onClick={() => highlight(b)}>
                      {b.formula ? "ƒ　" : ""}
                      {b.text}
                    </button>
                  ))}
                </div>
                {view?.detail.objects.map((o, i) => (
                  <details key={i}>
                    <summary>{o.kind} · 原页截取</summary>
                    <div
                      className="ms-crop"
                      style={{
                        aspectRatio: String(
                          (o.box[2] - o.box[0]) / (o.box[3] - o.box[1]),
                        ),
                      }}
                    >
                      <img
                        alt={o.kind}
                        style={{
                          width: 100 / (o.box[2] - o.box[0]) + "%",
                          left: (-100 * o.box[0]) / (o.box[2] - o.box[0]) + "%",
                          top: (-100 * o.box[1]) / (o.box[3] - o.box[1]) + "%",
                          height: 100 / (o.box[3] - o.box[1]) + "%",
                        }}
                        src={"data:image/png;base64," + view.image}
                      />
                    </div>
                    {o.cells?.map((r, j) => (
                      <p key={j}>{r.join("　")}</p>
                    ))}
                  </details>
                ))}
              </details>
              <div className="ms-find">
                <Search />
                <input
                  placeholder="查找本章条目、公式或标题"
                  value={needle}
                  onChange={(e) => search(e.target.value)}
                />
              </div>
              <div className="ms-nav">
                {detail.entries
                  .filter((e) =>
                    [e.body, e.title, e.kind, ...e.formulas]
                      .join("")
                      .includes(needle),
                  )
                  .map((e) => (
                    <button
                      key={e.code}
                      aria-pressed={item?.code === e.code}
                      onClick={() => open(e.refs[0].page, e.code)}
                    >
                      <b>{e.refs[0].page}</b>
                      <span>{e.title}</span>
                      <small>{e.kind}</small>
                    </button>
                  ))}
              </div>
            </div>
            <section className="ms-box ms-entry">
              <div className="ms-row">
                <h3>
                  <BookOpen />
                  本页知识点
                </h3>
                <small>{current.length} 条</small>
              </div>
              <div className="ms-row">
                {current.map((x) => (
                  <button
                    key={x.code}
                    aria-pressed={item?.code === x.code}
                    onClick={() => open(n, x.code)}
                  >
                    {x.kind === "证明依据"
                      ? x.title
                      : x.kind +
                        (current.filter((i) => i.kind === x.kind).length > 1
                          ? " · " + x.title.slice(0, 8)
                          : "")}
                  </button>
                ))}
              </div>
              {!item ? (
                <div className="ms-empty">
                  <FileText />
                  {page?.role || "等待生成草稿"}
                  <small>{page?.title}</small>
                </div>
              ) : (
                <>
                  <div className="ms-row">
                    <h2>{item.title}</h2>
                    <span className="ms-tag">
                      {item.blocked ? "有疑点" : item.verification}
                    </span>
                  </div>
                  <div className="ms-row">
                    <small>原文定位</small>
                    {item.refs
                      .filter(
                        (r, i, a) =>
                          a.findIndex((v) => v.page === r.page) === i,
                      )
                      .map((r, i) => (
                        <button
                          className="plain"
                          key={i}
                          onClick={() => open(r.page, item.code)}
                        >
                          第 {r.page} 页
                        </button>
                      ))}
                    <button
                      className="plain"
                      disabled={
                        busy !== "" ||
                        detail.dirty ||
                        !["draft", "live"].includes(detail.state)
                      }
                      onClick={() => setEdit(!edit)}
                    >
                      <PencilLine />
                      {edit ? "取消" : "修订"}
                    </button>
                  </div>
                  {edit ? (
                    <Editor
                      key={item.code}
                      item={item}
                      entries={detail.entries}
                      busy={!!busy}
                      save={(change) =>
                        void work("保存新版本并分析受影响的证明", async () => {
                          await api(ver + "/edit", change);
                          select([]);
                          setEdit(false);
                          write("");
                          approved(false);
                        })
                      }
                    />
                  ) : (
                    <>
                      <small>整理稿 · 公式请对照原图</small>
                      <div className="ms-body">{item.body}</div>
                      {item.shorthand && (
                        <div className="ms-info">{item.shorthand}</div>
                      )}
                      <details>
                        <summary>查看逐字引文</summary>
                        {item.refs.map((r, i) => (
                          <div key={i} className="ms-body">
                            第 {r.page} 页　{r.raw}
                          </div>
                        ))}
                      </details>
                      {item.basis.length > 0 && (
                        <div className="ms-row">
                          <small>命题与先修</small>
                          {item.basis.map((k) => {
                            const x = detail.entries.find((y) => y.code === k);
                            return (
                              x && (
                                <button
                                  className="plain"
                                  key={k}
                                  onClick={() => open(x.refs[0].page, x.code)}
                                >
                                  {x.title}
                                </button>
                              )
                            );
                          })}
                        </div>
                      )}
                      {task && (
                        <div className="ms-proof">
                          <h3>
                            <ScanLine />
                            数学证明智能体
                          </h3>
                          {task.reason ? (
                            <div className="ms-alert">
                              {task.reason}
                              <button
                                disabled={!!busy}
                                onClick={() =>
                                  void work("重试当前证明", async () => {
                                    await api(ver + "/tasks/" + item.code, {});
                                  })
                                }
                              >
                                单独重试
                              </button>
                            </div>
                          ) : (
                            <>
                              <small>
                                本机原文分析 ·{" "}
                                {task.reused_from
                                  ? "复用相同依据"
                                  : "从原页提取"}{" "}
                                · 未调用模型补证
                              </small>
                              {task.graph?.gaps.map((x) => (
                                <p key={x} className="ms-warn">
                                  {x}
                                </p>
                              ))}
                              {task.graph?.pitfalls.map((x) => (
                                <p key={x}>{x}</p>
                              ))}
                              <details>
                                <summary>
                                  推理步骤与提示依据 ·{" "}
                                  {task.graph?.nodes.length} 步
                                </summary>
                                {task.graph?.nodes.map((x) => (
                                  <div className="ms-node" key={x.id}>
                                    <button
                                      className="plain"
                                      onClick={() => {
                                        open(x.page, item.code);
                                        highlight(x);
                                      }}
                                    >
                                      {x.depends.join("、")}
                                      {x.depends.length ? " → " : ""}
                                      {x.id} · {x.role} · 第 {x.page} 页
                                    </button>
                                    <div>{x.text}</div>
                                    {x.evidence?.map((k) => {
                                      const target = detail.entries.find(
                                        (e) => e.code === k,
                                      );
                                      return (
                                        target && (
                                          <button
                                            className="plain"
                                            key={k}
                                            onClick={() =>
                                              open(target.refs[0].page, k)
                                            }
                                          >
                                            查看依据 · {target.title}
                                          </button>
                                        )
                                      );
                                    })}
                                    <small>{x.hint}</small>
                                  </div>
                                ))}
                              </details>
                            </>
                          )}
                        </div>
                      )}
                      {item.hints.length > 0 && (
                        <details>
                          <summary>分层提示预览</summary>
                          {item.hints.map((x, i) => (
                            <p key={i}>
                              {i + 1}　{x}
                            </p>
                          ))}
                        </details>
                      )}
                      <button
                        disabled={disallow}
                        onClick={() => mark(item.code)}
                      >
                        {subset.includes(item.code)
                          ? "移出复核范围"
                          : "加入复核范围"}
                      </button>
                    </>
                  )}
                </>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}

function Editor({
  item: x,
  entries,
  busy,
  save,
}: {
  item: Item;
  entries: Item[];
  busy: boolean;
  save: (v: object) => void;
}) {
  const [action, choose] = useState("edit"),
    [title, name] = useState(x.title),
    [body, change] = useState(x.body),
    [formulas, set] = useState(x.formulas.join("\n"));
  const [basis, link] = useState(x.basis),
    [other, merge] = useState(""),
    [second, secondTitle] = useState(""),
    [cut, at] = useState(0),
    [offset, locate] = useState(0),
    [part, index] = useState(0);
  const ref = x.refs[part];
  return (
    <div className="ms-editor">
      <select
        value={action}
        aria-label="修订方式"
        onChange={(e) => choose(e.target.value)}
      >
        <option value="edit">修订文字、公式与先修</option>
        <option value="split">拆分知识点</option>
        <option value="merge">合并同类条目</option>
      </select>
      {action !== "split" && (
        <label>
          标题
          <input value={title} onChange={(e) => name(e.target.value)} />
        </label>
      )}
      {action === "edit" ? (
        <>
          <label>
            整理正文
            <textarea value={body} onChange={(e) => change(e.target.value)} />
          </label>
          <label>
            检索公式 · 每行一条
            <textarea value={formulas} onChange={(e) => set(e.target.value)} />
          </label>
          <details>
            <summary>调整命题与先修关系 · {basis.length} 条</summary>
            <div className="ms-list">
              {entries
                .filter((y) => y.code !== x.code)
                .map((y) => (
                  <label key={y.code}>
                    <input
                      type="checkbox"
                      checked={basis.includes(y.code)}
                      onChange={() =>
                        link(
                          basis.includes(y.code)
                            ? basis.filter((k) => k !== y.code)
                            : [...basis, y.code],
                        )
                      }
                    />
                    {y.refs[0].page} · {y.kind} · {y.title}
                  </label>
                ))}
            </div>
          </details>
        </>
      ) : action === "merge" ? (
        <select
          aria-label="合并目标"
          value={other}
          onChange={(e) => merge(e.target.value)}
        >
          <option value="">选择另一条同类内容</option>
          {entries
            .filter((y) => x.kind === y.kind && y.code !== x.code)
            .map((y) => (
              <option key={y.code} value={y.code}>
                第 {pickPages(y)} 页 · {y.title}
              </option>
            ))}
        </select>
      ) : (
        <>
          <label>
            新条目标题
            <input
              value={second}
              onChange={(e) => secondTitle(e.target.value)}
            />
          </label>
          <small>
            分别点击正文和对应原文中的拆分位置，光标后的内容归入第二条。
          </small>
          <label>
            正文分界 · {cut}
            <textarea
              readOnly
              value={x.body}
              onSelect={(e) =>
                at(
                  Array.from(x.body.slice(0, e.currentTarget.selectionStart))
                    .length,
                )
              }
            />
          </label>
          <select
            aria-label="拆分原页"
            value={part}
            onChange={(e) => {
              index(+e.target.value);
              locate(0);
            }}
          >
            {x.refs.map((r, i) => (
              <option key={i} value={i}>
                第 {r.page} 页
              </option>
            ))}
          </select>
          <label>
            原文分界 · {offset}
            <textarea
              readOnly
              value={ref.raw}
              onSelect={(e) =>
                locate(
                  Array.from(ref.raw.slice(0, e.currentTarget.selectionStart))
                    .length,
                )
              }
            />
          </label>
        </>
      )}
      <small>保留原版和修订历史。新版本须重新核对变化内容。</small>
      <button
        disabled={busy}
        className="primary"
        onClick={() =>
          save({
            action,
            code: x.code,
            title,
            body,
            basis,
            formulas: split(formulas),
            other,
            second_title: second,
            cut,
            page: ref.page,
            offset: ref.start + offset,
          })
        }
      >
        另存为新草稿
      </button>
    </div>
  );
}
