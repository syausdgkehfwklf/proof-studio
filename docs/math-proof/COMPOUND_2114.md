# 复合数学语句校验与四轮答卷回放

2026 年 12 月 18 日 · 第 2.1.14 步 · [项目进度](../../PROGRESS.md) · [验收记录](../../TEST_REPORT.md)

**第四版 W4 原答卷现可交教师审阅，核验状态为“待核验”。** 七个节点的文字、理由、引用、假设范围和前驱均保持原样。程序没有代填前提，也没有自动判定证明正确。第四版只有 W4 一题，本次没有重新请求模型。

## 关键判断

W4 要求在给定反设下说明为什么 q∣P。仅知道 q∣N 还不足以得到 q∣P。取 P=3、N=4、q=2 即可看出，2∣4 成立，2∣3 不成立。这个例子中的列表只有 3，遗漏了素数 2，所以只能用它检验原句 L4 的推断理由。

在原题反设 L1 下，列表包含全部素数。L3 给出的 q 是 N 的素因子，因此 q 是素数，必等于列表中的某个 pᵢ。再由 L2 的乘积定义可知 q∣P。此处仍依赖反设，只完成了这一步局部推导。

| 位置 | 校验器如何处理原句 | 出错时的处理 |
| --- | --- | --- |
| 反例 L4 | 将“q=2 是素数且 q∣4”分成赋值、素性、整除三个事实。先读完赋值，再核算连等式、列表乘积和各项关系 | 将 q∣4 改为 q∣3，或让列表乘积不等于 P，均在 L4 停止 |
| n4 | 从 n3 引用的同一素因子前提分别核对“q 是素数”和“q∣N” | 即使 n5 额外引用 n3，n4 中的错误断言仍会被指出 |
| n5、n6 | n5 直接依赖 n1 和 n4。n6 结合 n2 的乘积定义与 n5 的列表归属。逐项核对同句中的断言 | n6 若声称“q∣P 且 q∤N”，会隔离 n6 和 n7。末句单写正确结论也不能消除这一错误 |
| n7 | 区分目标 q∣P 和被排除的直接理由 q∣N。核对解释中引用的反设、素性与乘积定义，并要求直接前驱已得出 q∣P | 如果把被排除的理由改成肯定依据，或把穷尽性归给 L2，则拒绝该终点 |

第四版提示词要求将结论和解释分栏。原答卷的 n7 将二者写在一起，审阅件保留原文并提醒将解释移至 `why`。程序核对了可识别的数学关系和依赖，教师仍需审查自由表述、推理适用范围与教学建议。

## 历史实测与当前回放

本次只读四轮 11 份调用记录，按轮核对 SHA-256 指纹。10 份有完整答卷，5 份可交教师审阅，4 份未完成，1 份需要澄清。首轮 W4 截断，未纳入这 10 份。下表保留当时的运行结果。回放仅在内存中替换模型响应和检索结果，经过当前的答卷读入、证明核对、依赖图与审阅回执流程。

| 轮次与题目 | 历史实测 | 当前回放 | 说明 |
| --- | --- | --- | --- |
| [第一轮 W1](../../evaluation/proof_results/W1-deepseek-official.json) | 未完成 | 待教师审阅 | 当前校验可交付局部结果 |
| [第一轮 W2 主用](../../evaluation/proof_results/W2-deepseek-official.json) | 未完成 | 未完成 · T7 n2 | 假设范围缺少直接前驱 |
| [第一轮 W2 千问补证](../../evaluation/proof_results/W2-qwen-official.json) | 需澄清 | 需澄清 · T6 L2 | 保留局部推导，仍需补充条件 |
| [第一轮 W3](../../evaluation/proof_results/W3-deepseek-official.json) | 未完成 | 未完成 · T5 a1 | 将待证命题用作前提 |
| [第一轮 W4](../../evaluation/proof_results/W4-deepseek-official.json) | 输出截断 | 无完整答卷 | 只核对存档 |
| 第二轮 [W1](../../evaluation/proof_results_v2/W1-deepseek-official.json)、[W2](../../evaluation/proof_results_v2/W2-deepseek-official.json)、[W3](../../evaluation/proof_results_v2/W3-deepseek-official.json) | 均待教师审阅 | 均待教师审阅 | 原有三项仍可交付 |
| [第二轮 W4](../../evaluation/proof_results_v2/W4-deepseek-official.json) | 未完成 | 未完成 · T6 L4 | 将局部推断无效误作原命题为假 |
| [第三轮 W4](../../evaluation/proof_results_v3/W4-deepseek-official.json) | 未完成 · T6 L4 | 未完成 · T7 n1 | 数值可复算，反设类型、作用范围和前驱仍有缺口 |
| [第四轮 W4](../../evaluation/proof_results_v4/W4-deepseek-official.json) | 未完成 · T6 L4 | **待教师审阅** | 原答卷七个节点全部保留，终点 n7，图结构一致 |

对照本轮改动前的离线结果，只有第四轮 W4 从未完成变为可交教师审阅。保留了[第四版实测报告](../数学证明智能体W4第四版复测.html)与[当时回放](../../evaluation/proof_replay_v4.json)。不同轮次的样本不能合并为第四版四题全通过，也不能据此估计模型稳定性。

## 复查

- 本轮 [99 项复合语句用例](../../tests/test_proof_compound.py)和[四轮存档回放](../../tests/test_proof_diagnosis.py)共 103 项通过。其中一项用整数乘法独立核对 2,304 组含变量的整除与不整除关系。另有 160 项相关回归通过，合计 **263 项**。
- 19 条原有消息样例通过结构检查。第一至第四版提示词标记仍兼容，第五版未定义，校验按预期拒绝。更改的 Python 文件通过 Ruff 检查。
- 检查范围限于这类素数表与相邻整数的局部证明。支持明确的合取、短连等式、素性、整除及有明确否定词的理由说明。未识别的关键事实需补充或改写。系统不执行输入表达式，也不能自动证明任意自然语言推理。
- 当前工作未访问工作数据库、调用外部模型、注册角色或发布资料。没有新增 API 费用。

在项目根目录运行以下命令可复核本轮 103 项专项检查。测试从存档读取原文，在内存中构造对照副本。

```powershell
.venv\Scripts\python.exe -B -X utf8 -m pytest -q tests/test_proof_compound.py tests/test_proof_diagnosis.py::test_four_archives_through_current_checker
```

相关实现包括[表达式识别与数值复算](../../backend/proof/expressions.py)、[局部推理依据](../../backend/proof/diagnosis.py)和[审阅提示与错误隔离](../../backend/proof/checks.py)。
