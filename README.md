# 知序 · 教学智能体工作台

## 整章课件

双击 [打开整章课件.cmd](打开整章课件.cmd)，或进入 **课程知识库 → 整章导入与复核**。选择《第一章 基础知识.pdf》v2 可看 79 页原件、整理稿和待核验证明。第 15 页可以分别查看两条整除关系和 10 步证明。[验收与使用说明](docs/chapter-01/验收报告.md) · [逐页清单](docs/chapter-01/逐页清单.md) · [复核记录](docs/chapter-01/异常与复核记录.md)

选择“导入课件”上传 PDF、PPTX 或 PPT。用同一资料编号上传修订版，用新编号导入另一份课件。整章与普通资料的入口独立，只有经过教师核验且发布的内容才能进入课堂。

本机已部署转换程序。迁移到其他机器时需要安装 LibreOffice 或将可执行组件置于 `.runtime/office/program`，并安装 `requirements.txt` 中的依赖。课件解析使用本机模型，独立于证明智能体的主备大模型设置。若旧版服务仍在 8765 端口运行，新入口可临时使用本机 8766 端口共享原数据库。

## 早期试点与角色

工作台运行在本机，已启用数学证明智能体和两个通信测试角色。第一章第 10 至 15 页已按知识点整理入库，原有六段摘编独立保留。千问与 DeepSeek 的官方配置独立保存。两个测试角色仍使用本地模型。

## 查看数学证明智能体

打开工作台后进入 **智能体管理 → 数学证明智能体 → 查看配置**，可核对主备模型与提示词。最近任务中的「数学证明协作测试 · 无外部调用」显示本机回传状态。数学证明任务由服务端授权。普通调试不能读取教师审阅件。详见[本机截图、任务编号与复查命令](docs/math-proof/REGISTRATION_2115.md)。

## 查看第一章知识库

双击 [打开课程知识库.cmd](打开课程知识库.cmd)，或在工作台进入 **课程知识库 → 课件与核验**。默认展示「为什么 q 能整除 P？」。可切换到 q∣N 对比依据，点「查看原页」核对公式，展开「分层提示」检查候选问题。22 个条目均待核验，尚未发布。普通文件上传进入「普通资料与摘编」，不会自动成为课堂依据。

[查看桌面效果](docs/course-review.png) · [查看窄屏效果](docs/course-mobile.png) · [查阅入库、复测及审核说明](docs/COURSE_KB_REPORT.md)

## 配置千问和 DeepSeek

1. 双击 [配置官方模型.cmd](配置官方模型.cmd)，或从工作台进入 **模型管理**。如果新开了命令行窗口，请在使用期间保持打开。
2. 在 **Qwen4-Max** 卡片点击 **填写密钥**，使用[千问 AI 平台按量付费密钥](https://platform.qianwenai.com/docs/api-reference/preparation/api-key)。[Token Plan](https://platform.qianwenai.com/docs/token-plan/token-plan-permissions-and-usage) 不适用于自定义应用后端。
3. 在 **DeepSeek V4.1 Flash** 卡片填写 [DeepSeek 开放平台](https://platform.deepseek.com/api_keys) 的独立密钥。两张卡分别点 **保存配置**。显示“待验证”即表示已在本机加密保存，尚未调用供应商。
4. 需要验证时，分别点 **验证连接 → 发送测试**。每次只向所选平台发一道固定算术题，可能产生少量费用。若已安排由开发助手执行，保存后只需告知“已填写”，避免重复扣费。结果显示在对应卡片和“运行日志”中。

密钥不在页面上回显。“管理配置”里留空保留原密钥，填新值可替换，勾选清除并保存可移除本机副本。替换或清除会重置该平台的验证状态。清除本机副本不会撤销供应商处的密钥。请勿向聊天发送密钥、登录链接或包含凭据的截图。

## 在当前电脑打开

1. 在项目文件夹里双击 **启动工作台.cmd**。已有服务时会复用本机实例，浏览器通过临时凭据进入工作台。新启动时请保留命令行窗口。
2. 打开“课程知识库”，输入“素数有无穷多个”并检索。第一条命中应指向课件第 15 页。
3. 打开“协作调试”，选择“请求测试员”和“指定协作 · 检索测试员”，保留“仅调试”，点击“运行任务”。结果抽屉展示主任务、子任务、引文和耗时。
4. 在“模型管理”中测试本地模型。要改用其他供应商，可新建兼容配置，测试连接后到“智能体管理”编辑目标角色并选择该模型。只选择非 GPT 模型。外部请求会发送任务上下文并可能计费。

本机地址为 [http://127.0.0.1:8765](http://127.0.0.1:8765)。直接打开网址或会话过期时，可重新双击启动脚本进入。也可以在本机登录框中填写 .runtime/console.key 的内容。不要把该文件、登录链接、供应商密钥或 .runtime 目录发给他人。点击左下角锁形按钮可退出当前标签页。

通过命令行启动的实例可在对应窗口按 Ctrl+C 正常停止。项目数据库由本机脚本独立管理，停止之前请等当前任务结束。嵌入模型与语言模型均保存在项目目录中，无需每次重新下载。

## 开发与复现

当前工作区已经安装依赖、构建前端并初始化数据库。以下 PowerShell 命令仅用于在新的 Windows x64 工作区重建环境。需要 Python 3.13 和 Node.js 24，并能访问依赖及模型下载源。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe prepare.py
npm.cmd --prefix frontend ci --ignore-scripts
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -X utf8 -m backend.sample
.\启动工作台.cmd
```

prepare.py 从固定来源获取模型、分词器和 pgserver 的独立 PostgreSQL 二进制文件，校验五个下载文件的 SHA-256。它不安装系统级数据库服务。上述命令建立运行环境和[课程摘编](backend/sample.py)，不会复制历史任务或凭据。新环境恢复六页原件的步骤见[试点复测说明](docs/COURSE_KB_REPORT.md)。

前端开发可单独运行 npm.cmd --prefix frontend run dev，其 /api 转发至本机 8765 端口。正式工作台使用构建后的 frontend/dist。不要将本机开发服务直接发布到公网。

## 交付资料

- 数学证明智能体的[工作流程](docs/math-proof/WORKFLOW.md) · [系统提示词](docs/math-proof/SYSTEM_PROMPT.md) · [工具调用](docs/math-proof/TOOLS.md) · [输入输出规范](docs/math-proof/CONTRACT.md) · [设计验收](docs/math-proof/CHECKS.md)
- [数学证明拆解规则](PROOF_DECOMPOSITION.md) · [课件案例与纸面验收](docs/PROOF_DECOMPOSITION_CASES.md)
- [共享课程知识库设计](COURSE_KNOWLEDGE_BASE.md) · [素数证明溯源、导学提示与验收用例](docs/COURSE_KB_WALKTHROUGH.md)
- [数学证明模型实测 · 交互报告](docs/数学证明模型实测.html) · [核验依据与复现步骤](MATH_MODEL_EVALUATION.md)
- [官方模型配置](docs/official-models.png) · [工作台截图](docs/overview.png) · [课程检索](docs/library.png) · [任务回传](docs/trace.png)
- [进度与下一步](PROGRESS.md) · [总计划](PROJECT_PLAN.md) · [前测、可视化与导学搭建计划](docs/后续搭建计划.md) · [授权规则](AGENTS.md)
- [系统架构](ARCHITECTURE.md) · [智能体名录](AGENT_REGISTRY.md) · [通信协议](AGENT_PROTOCOL.md) · [验收记录](TEST_REPORT.md)
