# 桥史社区记忆馆语音导览

录音编辑登记采编单上的普通话和粤语原件。馆务员校样、签发，东西听台分批收件并实际试播。观众到站领播，值班员退用多余副本，接班人员按原班号或册号读取实播和实退账。本地演示以拼接安装在听台的 UTF-8 片段模拟实播，段件的时长使用原件元数据中的整数毫秒。

## 运行

需要 Python 3.11，使用标准库。以下命令在项目根目录运行。

```sh
python3 -B check_project.py
python3 -B -m app.demo
python3 -B -m app.office.desk init --root ./var
python3 -B -m app.office.desk serve --root ./var --port 8000
```

`check_project.py` 由控制台提供。直接检出已导出的源码时也可运行 `python3 -B -m unittest discover -v`。演示使用临时目录及操作系统分配的环回端口。值班服务由一个进程顺序受理请求，馆务和东西台分别保存在 `office.sqlite3`、`east.sqlite3` 和 `west.sqlite3`。重开使用原 `--root`。初始化只补缺项，样例草稿、递送状态、播放序号和原册均可保留。首次初始化生成库间认证密钥，示例的业务编号、段件、班次和事件顺序固定。

## 一班的业务顺序

1. 编辑登记具名修订，绑定有序段号、原件和毫秒范围。
2. 馆务校样。普通话 `[0,1200)`、`[1200,2000)` 得 2000 毫秒，粤语 `[0,900)`、`[900,1800)` 得 1800 毫秒。段号从一递增，前段末点须等于后段起点。
3. 签发合格校样，固化正式讲词的修订、段序、原件和总长。发布后收到首份可播确认才将该讲词登记开放。
4. 听台分批收件，核对每件的修订、段号、区间及原件。到齐后依正式顺序读取，试播成功才注册可播副本。
5. 观众从指定听台领播。存在多份本站副本时按副本号排序选第一份可播副本，每次成功分配本站下一实播序号。
6. 馆务看到同一正式讲词还有保障，核准西台退用。西台可断联后凭已领许可实退。
7. 西台凭原许可复领首次原执，接通递送后馆务按原号核回。东台照常供听。
8. 闭馆停止本班的新领播和新许可。馆务等两台班次来源和已签许可结局齐备，核对出处后封册。接班员按原号读取固定内容。

## HTTP 接口

在 `127.0.0.1` 使用 `POST` 送 JSON 对象，响应也是 JSON。`east` 和 `west` 分别表示东西台。下表中的字段按需组装为同一个 JSON 对象。业务拒绝及等待可直接读响应的 `status` 和 `reason`。请求格式、未知号、身份冲突分别用 HTTP 400、404、409，校验来件错误可用 422，响应含 `error`。本机入口面向值班操作和演示，服务端会认证库间传递的许可和原执。

| 路径 | 来件与结果 |
| --- | --- |
| `/record` | `revision_id`, `title`, `segments`。段对象含 `number`, `start_ms`, `end_ms`, `source`。已有同参可重报，未校样草稿可带 `edit: true` 修改，已经校样的内容用新修订号。 |
| `/revision` | 按 `revision_id` 读登记的原修订。 |
| `/preview` | 按 `revision_id` 校样，可同时带 `title`, `segments` 先登记。成功为 `passed` 并给 `preview_id`、`duration_ms`。失败为 `invalid` 并给 `empty_recording`、`missing_sequence`、`gap`、`overlap` 或 `invalid_interval`。已判校样原样读回。 |
| `/publish`、`/edition` | 前者按 `preview_id` 签发，后者按 `edition_id` 读正式段件清单。未知或不合格校样不能签发。 |
| `/install` | `station`, `edition_id`, `install_id`, `pieces`。每件带正式段字段及 `revision_id`, `audio`。空或 `null` 音段会在试播时报错，可补同身份可读原件。成功为 `confirmed` 并给 `copy`，少件为 `waiting_segments`，串版报 `mixed_revision`。已确认副本的原件固定。 |
| `/play` | `station`, `edition_id`。返回 `played`、组装后的 `audio` 和 `play` 原出处。本站无可播副本返回 `unavailable`。 |
| `/permit` | `request_id`, `station`, `edition_id`, `copy_id`。返回 `issued` 和可转交的 `permit`，`waiting` 供原号续查，或 `refused`。原请求同参可复领，改参报错。 |
| `/void-draft` | `request_id`。可作废尚在等待且从未获准的申请，给出明确作废来件，已签许可须按原号核回。 |
| `/execute` | `station`, `permit`。提交原来件。返回 `retired` 和首次 `receipt`，同参再投原样复领，已作废来件拒办。 |
| `/local-outcome` | `station`, `permit_id`。在听台读 `retired` 和原执，尚无原执时为 `pending`。 |
| `/lookup` | `permit_id`。读馆务原单，可另带 `pull: true` 从已接通听台取回，或带 `receipt` 递交原执。返回 `pending`、`retired` 或 `voided`。 |
| `/link` | `station`, `online`。显式控制跨库递送。断联期间本站仍可领播、兑现既有许可、读本站原执。恢复递送后可按原号核回。 |
| `/station-events` | `station`, `shift_id`。在本站读取班次内实际播放和首次实退，班次记录可用于复核。 |
| `/book` | `shift_id` 或 `book_id` 二选一。首次按班号开始收账，齐备后为 `signed`。等待时返回原因且无册号，已签册按任一原号读取。 |
| `/shift` | `shift_id`。上一班签册后开下一班，原班号重报只读回已有状态。 |

正常值班处理完一张已签许可并核回后才签下一张。可以把 `/permit` 的原来件暂存后再投到本站，也可在 `/execute` 提交后暂不将响应交回馆务，以复跑失答。封班时，本机值班入口统一停止新增受理，递送开关仍决定该台班次来源是否已到馆务。已领的许可可以在收账期间兑现，直到馆务按原号取得结局。每条实播按台号和本机序号对账，同一首次实退从两侧收集也只入册一次。
