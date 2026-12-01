# 赞助试听办理接口

原有发行、听台、递送及班册接口见 README.md。赞助试听共用一个 `POST /listen-credit`，请求和响应为 JSON。以下是新增业务接口。现有馆务和东西台仍使用各自的库，继续沿用统一的收账截点。

| `action` | 请求字段 | 办成时返回 |
| --- | --- | --- |
| `open` | `request_id`、`edition_id`。由馆务在公开班次内办理，两台均已确认该正式版可播。开妥后两台各自具备一份初听资格。 | HTTP 200，`status: "opened"`、`group_id`。 |
| `play` | `group_id`、`station`、`request_id`、`segment_number`。补听同时交 `authorization`，其余是初听。段号为正式清单的整数序号。 | HTTP 200，`status: "played"`、本站实际播放的 `audio`、`receipt`。 |
| `claim` | `group_id`、办理台 `station`、目标台 `target_station`、`request_id`、含两张初听原执的 `receipts`，可附 `handoffs` 数组。两张原执的先后顺序不影响资格。 | HTTP 200，`status: "authorized"`、`target_station`、可交给目标台的 `authorization`。待核用 HTTP 202，返回 `status: "pending"`、`next_station` 及应继续转交的 `handoffs` 数组。 |
| `status` | `group_id`、`station`。查询对业务状态无副作用。 | HTTP 200，本站所知 `eligibility`（`unknown`、`eligible` 或 `ineligible`）、`claim_status`（`none`、`pending`、`authorized` 或 `spent`）、`target_station`、本站的 `initial_receipt` 与 `supplement_receipt`。尚不知的目标和未产生的原执以 `null` 表示。 |

台号为 `east` 或 `west`。实播原执包含 `group_id`、`station`、`edition_id`、`segment_number`、`copy_id`、本站实播 `sequence` 及 `kind`（`initial` 或 `supplement`）。原执、授权和交接件可由值班员原样转交，由收件方核实。片段按正式版和段号认定，同样的 `audio` 可以来自两个不同原段。实播原执应指向实际供听的副本。

馆务递送用原 `/link` 控制。开妥后，可将东西台的递送均设为 `false`，再走 `play`、`claim` 和 `status`。离线裁决及领播只依办理台本站账和此次明确交入的原件。值班员按 `next_station` 继续携交初听原执和回报所指交接件。服务文档需给出实际采用的统一口径和转交方法。

`open` 的办理号由馆务识别，现场办理号按组、台和动作识别。待核申领可带新取得的交接件按原号续办，目标和双初听原执保持原样。成功后同号同参复领首次结果。待核为 202，未知组或段为 404，原号改参、串组串台、办理冲突或新支用失格为 409。无可播副本时没有新实播原执。开始原班收账后，赞助试听只保留查询和成功原号复领。赞助原执由 `status` 提供，原班册继续记录普通整版领播和退用。

## 请求演练

`listen_credit_fixture.prepare(desk)` 经现有接口冻结一份三段讲词并在两台试播确认。第 1 段和第 3 段都为「请看石桥。」，出处不同。第 2 段为「渡口在下游。」。

- 开妥后断开两台的馆务递送。两台各首听第 1 段，把两张原执带去申请西台补听。按服务回报转交至办妥，西台凭授权播第 2 段。东台即使收到同一对初听原执，也不能再播第 3 段。按台查回两张初听原执和西台的补听原执。
- 在新班对同一对初听原执分别提出东、西目标，可以先各交一次再互递来件，也可以先办成一个目标再交相反请求。照公布口径交齐原件，最多一个目标具备首播资格。若东西分别首听第 1 和第 3 段，则不能补回。
- 补听成功后弃置回包，在原库重开并原样重投。回报原声音与原执，实播序不增长。随后用同号改段得到 409。站端已退用时尝试首次补听，仍没有新实播。原班进入收账后可查、可复领，不能新增办理。

## 运行和核验

`python3 -B listen_credit_fixture.py check` 经环回 HTTP 检查样例准备、断联时的原整版播放、弃置回包后的同库重开及原收账。夹具通过 `tests.fixture.DeskFixture` 发请求和重开服务，`discard_reply` 用于弃置已处理请求的响应。原回归命令为 `python3 -B check_project.py`。

`.pointwise-runtime.json` 登记本地 API 启动、就绪路径和核验、演示命令。命令使用参数数组，启动接收清单提供的环回地址与端口。完成新功能后，使清单的 `verify` 覆盖新增业务并保留原回归失败的退出码，`demo` 展示凭双初听原执完成一次真实补听。
