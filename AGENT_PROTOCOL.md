# 智能体注册与通信协议 v1

下文记录现有平台协议。数学证明角色沿用任务外层格式，内部使用 [proof/1 消息](docs/math-proof/CONTRACT.md)绑定材料并隔离教师审阅件与导学提示。第 2.1.15 步已完成[正式注册与协作测试](docs/math-proof/REGISTRATION_2115.md)。

**第 2.2.11 步已在隔离环境实现[前测与模拟导学协作](docs/pretest/前测注册与模拟交接.md)。** 按 [pretest/1](docs/pretest/交接消息与证据.md)区分正式交接、短诊断请求和回传。工作库未注册这两个角色。

## 前测协作的授权边界

服务端通过 `collaboration.PretestHub` 发起诊断、交付、短题请求与当前活动查询。按课次、匿名学习范围、教师决定、任务和断点核权。诊断和短题分别建立独立 v1 任务，避免重复进入同一调用链。通用任务只保存 `ref` 和 `receipt`，学生字段留空，关闭普通记忆、检索、模型重试与备用机制。通用 HTTP 调试与模型委派均不能调用两个受控标识。

`waiting` 表示等待作答，`review` 表示交教师，`applied` 表示活动已应用，`closed` 表示旧交接已结束。上述状态与 v1 任务的运行状态分别记录。重放前再次核对当前授权，交付与进度在同一事务保存。当前回执不能替代教师复核，也不能直接显示为学情结论。

## 证明协作的授权边界

服务端调用 `collaboration.request_proof(parent_id, requester, binding, access, work, call_limit=0)`。请求角色须启用、可转交且有证明协作权限。父任务登记与签发使用同一事务，子任务由协作中心派发，学生身份不随任务传递。调用预算默认是零。任务完成时，受信任的调用方只取得回执，通用历史只显示父任务摘要。审阅件按课程、所有者、阶段、有效期和原始依据再次核验授权。

相同编号和相同请求完成后可在授权范围内复用回执。并发重复提交、已中止任务或同号不同内容返回 409。撤销授权后再次请求不返回原审阅件编号。通用 HTTP 请求不能携带证明授权或指定证明路由。受控角色的 `proof` 模式只能由注册程序设置，不接受普通角色编辑器新增证明权限。

当前 `request_proof` 拒绝 `hint` 用途。导学单级提示按课程版本、节点、阶段和开放级别单独核验。后续联调须分别验证教学提示、数学核验回执和教师审阅件的可见范围，不能把回执当作可展示的数学结论。

## 身份与接口

所有请求使用 UTF-8。除健康检查和学生自己的记录查询，管理接口需要开发者 Bearer 凭据。浏览器通过启动脚本获得会话。接口不会向页面返回供应商密钥。

| 路径 | 方法 | 目的 |
| --- | --- | --- |
| /api/health | GET | 查看服务与数据库版本 |
| /api/state | GET | 获取角色、模型、资料、课程、学生代号、最近 80 个主任务和 60 条调用记录 |
| /api/models、/api/models/{id} | POST、PUT | 新增、编辑模型配置 |
| /api/models/{id}/test | POST | 对该模型单独发送 input，不走重试和备用模型 |
| /api/agents、/api/agents/{id} | POST、PUT | 注册或更新角色，启停通过 enabled 字段完成 |
| /api/agents/{id}/versions | GET | 按版本倒序返回历史配置 |
| /api/tasks、/api/tasks/{id} | POST、GET | 执行任务、查询该任务及其后代 |
| /api/sources、/api/sources/{id} | POST、GET 或 DELETE | 表单导入或更新、浏览片段、移除资料。更新用 replace 指定原 ID，first 设置首个页码 |
| /api/search | POST | 以 input 检索，返回 hits 和缺失证据提示 |
| /api/courses、/api/students、/api/evaluations | POST | 创建课程、匿名代号、人工评价 |
| /api/students/{id}/records | GET | 管理员查看指定学生记录 |
| /api/student/{id}/records | GET | 学生凭本人凭据查询本人交互与评价 |

## 注册与调用

角色注册需要 name、capability、prompt、model_id。可选 kb、memory、enabled、delegates 与 output_mode。角色只能关联课程共享库，delegates 是可调用角色标识的列表。text 使用模型生成，forward 在有下游结果时原样转交，quote 仅摘录知识库原文并且必须是调用末端。

以下请求可在本地默认角色配置上执行。

```json
{
  "task_id": "example-001",
  "receiver": "relay",
  "task_type": "collaborate",
  "input": "证明素数有无穷多个时，为什么 q 整除 P？",
  "context": {"topic": "反证法", "student_id": null},
  "route": ["lookup"]
}
```

- task_id 由客户端生成，最多 64 位，限字母、数字、下划线和连字符。sender 和 parent_task_id 由调度器填写，客户端不得自称另一个角色。
- debug 只执行本角色。collaborate 可指定至多三个后续接收者。未指定时，模型可以直接回答，或提出包含 delegate 与 input 的请求。平台逐跳检查权限，不能调用未启用或未经许可的角色。
- 返回状态为 running、done 或 failed，附有接收者、发送者、上级任务、角色版本、输入、结果、错误、引用、时间与下一步。next_action 的 return 表示向上级回传，finish 表示结束，review 表示人工检查。
- 同一链条不允许重复角色，最多四层。单次模型调用预算 45 秒，任务链预算 100 秒。部分连接错误、限流、超时和临时服务故障可重试一次，再尝试显式配置的一个备用模型。外部网络或本地推理尚在执行时，超时检查会在阻塞操作返回时生效。
- 相同编号和相同请求复用第一次的状态。编号相同而内容不同返回 409。失败记录保留，新尝试使用新编号。重启时未结束的任务标记为失败，已完成的子任务仍可查看。主任务只能写入一份评价。
- 常见异常包括 401 未登录、403 权限不足、404 目标缺失、409 状态冲突、422 输入不合法、502 模型不可用和 504 超时。
