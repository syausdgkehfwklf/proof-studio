import { useState } from "react";
import {
  Brain,
  CircleCheck,
  CircleAlert,
  KeyRound,
  LockKeyhole,
  Settings2,
  Zap,
} from "lucide-react";
import { fmt, type Model } from "./api";

export function isOfficial(m: Model) {
  return m.provider === "qianwenai" || m.provider === "deepseek";
}

function platform(m: Model) {
  return m.provider === "qianwenai" ? "千问 AI 平台" : "DeepSeek 开放平台";
}

function status(m: Model) {
  if (!m.has_key) return "待填密钥";
  if (!m.probe_status) return "待验证";
  if (m.probe_status === "done") return "验证通过";
  return m.probe_status === "timeout" ? "验证超时" : "验证失败";
}

export function OfficialCard({
  model: m,
  edit,
  probe,
}: {
  model: Model;
  edit: () => void;
  probe: () => void;
}) {
  const good = m.probe_status === "done";
  const Icon = !m.probe_status ? KeyRound : good ? CircleCheck : CircleAlert;
  return (
    <section className={"official " + m.provider}>
      <div className="providerRow">
        <span className="providerName">{platform(m)}</span>
        <span className={"probeState " + (m.probe_status || "")}>
          <Icon />
          {status(m)}
        </span>
      </div>
      <h2>{m.name}</h2>
      <code>{m.model}</code>
      <div className="modelDetails">
        <Brain />
        {m.thinking ? "思考已开启" : "思考已关闭"} ·{" "}
        {m.max_tokens.toLocaleString("zh-CN")} Token 上限
      </div>
      <small>
        {m.probed_at
          ? "最近验证 " +
            fmt(m.probed_at) +
            " · " +
            m.probe_ms +
            " ms · " +
            (m.probe_tokens ?? "—") +
            " Token"
          : m.has_key
            ? "密钥已加密保存，可单独验证连接。"
            : m.provider === "qianwenai"
              ? "使用千问按量付费密钥，不支持 Token Plan。"
              : "使用 DeepSeek 开放平台单独申请的密钥。"}
      </small>
      <div className="pair">
        <button className={m.has_key ? "" : "primary"} onClick={edit}>
          {m.has_key ? <Settings2 /> : <KeyRound />}
          {m.has_key ? "管理配置" : "填写密钥"}
        </button>
        <button
          className={m.has_key && !good ? "primary" : ""}
          disabled={!m.has_key}
          onClick={probe}
        >
          <Zap />
          验证连接
        </button>
      </div>
    </section>
  );
}

export function OfficialSettings({ model: m }: { model: Model }) {
  const [thinking, setThinking] = useState(m.thinking);
  const [clear, setClear] = useState(false);
  const fixedTemperature = m.provider === "deepseek" && thinking;
  return (
    <>
      <div className="fixedProvider">
        <strong>
          {platform(m)} · {m.model}
        </strong>
        <small>{m.endpoint}</small>
      </div>
      <label className="field">
        <span>{platform(m)} API Key</span>
        <input
          name="key"
          type="password"
          autoComplete="new-password"
          spellCheck={false}
          required={!m.has_key}
          disabled={clear}
          maxLength={4096}
          placeholder={
            m.has_key
              ? "留空保留原密钥，输入新密钥可更换"
              : "在本机粘贴 API Key"
          }
        />
      </label>
      {m.has_key && (
        <label>
          <input
            type="checkbox"
            name="clear"
            checked={clear}
            onChange={(e) => setClear(e.target.checked)}
          />
          清除本机保存的这把密钥
        </label>
      )}
      <small className="secretHelp">
        <LockKeyhole />
        <span>
          {m.provider === "qianwenai" && "请使用按量付费密钥。"}
          密钥在本机加密保存，保存时不调用模型。请勿在聊天中发送密钥。
        </span>
      </small>
      <label>
        <input
          type="checkbox"
          name="thinking"
          checked={thinking}
          onChange={(e) => setThinking(e.target.checked)}
        />
        开启思考模式
      </label>
      <div className="pair">
        <label className="field">
          <span>温度</span>
          <input
            type="number"
            name="temp"
            min={0}
            max={2}
            step=".01"
            required
            defaultValue={m.temperature}
            readOnly={fixedTemperature}
          />
        </label>
        <label className="field">
          <span>最大输出 Token</span>
          <input
            type="number"
            min={256}
            max={16384}
            name="max"
            required
            defaultValue={m.max_tokens}
          />
        </label>
      </div>
      <small>
        {fixedTemperature && "DeepSeek 开启思考时不发送温度参数。"}
        {m.provider === "qianwenai" &&
          thinking &&
          "千问思考预算取总输出上限的 75%。"}
        以上设置用于正常调用，连接验证使用固定的低用量参数。
      </small>
    </>
  );
}

export function OfficialProbe({ model: m }: { model: Model }) {
  return (
    <>
      <div className="fixedProvider">
        <strong>
          {platform(m)} · {m.model}
        </strong>
        <small>{m.endpoint}</small>
      </div>
      <label className="field">
        <span>固定测试问题</span>
        <input name="input" readOnly value="13 加 8 等于多少？请只回答数字。" />
      </label>
      <p>
        仅向该平台发送一次请求，可能产生少量费用。关闭思考，输出上限为 64
        Token，不附带课件、学生信息或对话记录。
      </p>
    </>
  );
}
