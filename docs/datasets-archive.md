# Public OpenRouter Datasets archive

Source: OpenRouter, https://openrouter.ai/apps and https://openrouter.ai/rankings, as of the `meta.as_of` value in each response. Dataset content is licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). This collection adds no private account usage or individual sessions.

## Coverage

The independent `collect-datasets.yml` workflow uses the existing `OPENROUTER_API_KEY` Actions secret. It does not change the original dashboard or `refresh.yml`.

* `app-rankings`: one UTC source day per request, from 2025-01-01 through yesterday. Both `popular` and `trending`, each with unfiltered scope, four category groups, and fifteen documented subcategories (40 slices/day). Filters are independent, not a Cartesian product. Hidden/private apps are excluded by OpenRouter; related aliases are merged upstream. Trending is **absolute excess growth** against three preceding equally sized periods, not percentage growth. Daily observations are not whole-market traffic. Provider tokenizers differ.
* `rankings-daily`: overall plus five modality and five context-bucket slices at daily period; twelve category and two language-type slices at weekly period. Category and language-type token totals come from sampled, upsampled estimates, not the exact daily dataset. Text/image_output refer to output modality; image/audio refer to input modality; tool_calling selects rows with tool calls. Context buckets concern request context length, not a model's advertised maximum. Do not sum overlapping slices into a platform total. No unsupported category × modality combinations. Yearly windows respect the 366-day limit. Also stores recent 14-day windows. Weekly labels and trailing weeks can extend past requested bounds; they do not represent independent daily usage. Month is a derived aggregation of source weeks and is not separately downloaded. Existing dashboard remains unchanged.
* `session-cost`: daily retrieval of the full available unfiltered paginated response. Source refreshes **weekly**, typically describing a rolling window (`window_days`, `window_end_date`). Median session cost is not per-token price or cost per successful task. No historical date parameter exists: only snapshots observed from collection start can be retained. Apps are not pooled. Four turn ranges are retained as returned. A changing `as_of` alone is not proof of a new immutable source snapshot.

App pagination permits offsets 0 and 100 with limit 100 (at most 200 visible ranked rows/slice); session pagination permits offsets 0..5000 with limit 500 (at most 5500 cells). A full final allowed page is recorded `pagination_cap`, never claimed complete. Empty data is `source_empty`, not zero use, and is revisited after 14 days for recent dates or 90 days for source dates more than 30 days old. Source rejection is retried after seven days; transient errors after one day. Old successful app responses are preserved; current-year rankings are refreshed with new date windows, and all previous raw responses remain available. Apps may be revised upstream after their first successful collection: this archive does not assert they are immutable or automatically refresh all historical app dates.

## Scheduling and bounded backfill

The daily schedule is 07:45 UTC (GitHub may delay it). Most recent source day and current session snapshot have priority, followed by rankings windows, then up to 10 due historical failed tasks, then previously unattempted app history newest-first with all slices interleaved per day, then remaining due retries. The bounded failure lane selects the earliest retry date first (then oldest checked date and stable task ID), includes source_error/deferred_error/invalid_response, and excludes known source_empty results. Historical app tasks need at most two requests each, so the lane uses at most 20 requests of the existing 450-request daily lease. This is priority within the same budget, not an extra quota or a guarantee after exhausted budget, rate limits, or cancellation. Failed tasks are rescheduled normally; empty-result retries cannot starve the initial backfill. Production is disabled initially in `config/datasets.json`: the initial run is a maximum 12-request contract probe. After reviewing actual responses, set `production_enabled` to true to enable bounded daily backfill.

On 2026-10-19 the plan contains 26,240 app slices, 75 rankings windows, and one current session snapshot, before pagination. This is **not** an assertion these dates/cells all exist. At 450 requests/day minus ongoing current collection, history requires roughly 2–5 months depending on pagination, emptiness, errors and rate limits. Two additional exact-day probes are queued for 2025-06-15 and 2025-07-15, absent in the first annual response. They are subject to the same budget and do not assert permanent source loss. Exact pending counts are in `latest-report.json`. Do not label initial partial backfill complete.

Requests are spaced at least 2.2 seconds apart, below the documented 30/minute/key ceiling. A durable lease reserves up to 450 requests/day **and commits that reservation before any API calls**. Fifty requests are left for the existing yearly refresh (currently two daily calls) and manual reruns. This bounds this collector, not all uses of the account: calls from other repositories or tools are not observable. HTTP 429 immediately stops requests until at least the next UTC day and honors a longer Retry-After. Every attempted call consumes a reservation, including HTTP/network errors. A hard-cancelled job can waste the unused reserved budget but cannot reclaim it and overrun the same day's collector cap. The original and new jobs share concurrency group `refresh` to avoid competing writes. A failed final Git push fails the workflow and retains a short-lived recovery artifact; a successful API call alone is not durable collection.

## Evidence and use

* `data/datasets/raw/<endpoint>/<fetch-date>/<sha256>.json.gz`: exact successful JSON bytes, losslessly compressed, content-addressed.
* `attempts/<UTC-date>/<ordinal>.json`: request parameters, HTTP status, timestamp, byte length, SHA-256 of uncompressed and compressed response, raw path, returned metadata and rows. Error response bodies and all headers are intentionally excluded to prevent credential reflection.
* `checkpoint.json`: task identities and page references, source states, next retry date, daily budget and leases. Source dates are in request params; fetch dates are separate.
* `reports/` and `latest-report.json`: run counts, remaining work and budget state.

Use only the page list for a particular task result when combining pages, and verify both SHA-256 values. Preserve the response metadata. Never concatenate every raw file: successive windows and snapshots intentionally overlap. Weekly observations crossing yearly query windows can also repeat. Deduplicate for analysis by source endpoint, slice, source period/date, and identity, with a declared revision-selection rule; retain previous versions and provenance. This archive is deliberately raw, not a silently harmonized research panel. Completeness flags describe the API pagination, not the entire platform. Individual source failures, unavailable historical dates, and exclusions must be reported explicitly.

Run offline tests: `python -m unittest discover -s tests -v`. Show the query plan without credentials: `python scripts/collect-datasets.py --plan`. Never put keys into source, command arguments, logs, or exported files.

Documentation checked 2026-10-19:
- https://openrouter.ai/docs/api/api-reference/datasets/top-apps-by-token-usage
- https://openrouter.ai/docs/api/api-reference/datasets/daily-token-totals-for-top-50-models
- https://openrouter.ai/docs/api/api-reference/datasets/cost-per-session-by-harness-and-model

## Session-cost 版本与研究筛选（2026-10-30）

所有安全且通过响应级校验的原始分页继续保留在 `raw/`，每次请求记录仍在
`attempts/`，不覆盖或删除旧版本。不通过安全校验的响应体仍不入库，防止凭据或
私人字段泄露；保留请求状态与哈希，不能声称这种响应体已归档。

新增 `versions/session-cost/<batch_id>.json` 为派生索引，每次计划采集结束自动更新。
它从原有 attempts/raw 离线重建，包含同一查询及抓取日内从 offset=0 开始的一批
请求；再次 offset=0 即新批次，跨抓取日不拼接。相同正文可以共享内容寻址 raw，
但各次请求、抓取时间和批次仍独立记录。中断批次续页时，同一批次索引可更新，
原始 attempts/raw 不变。旧数据没有新标签时可离线生成，不需要补抓。

每页索引包含：请求时间、源 `as_of`/`version`/窗口、offset/limit、attempt/raw 路径、
原始体与 gzip SHA256、长度、行数和完整性校验结果。批次包含源版本一致性、
分页完整性、`status`、`research_eligible` 和原因。`observed_rows` 是各页观测数，
不表示可合并的完整截面。例如 A 版本第一页500条加 B 版本第二页137条会标
`inconsistent`、完整性 `unconfirmed`、`research_eligible=false`；不会被包装为
两版完整数据或同一版637条。匹配窗口但不同 as_of 也不放行。

离线重建标签（不调用 API、不改 checkpoint/历史 raw）：

    python scripts/collect-datasets.py --root data/datasets --index-session-cost

研究导出（只读、无需密钥；完整历史批次，不盲目只保留最新版）：

    python scripts/collect-datasets.py --root data/datasets --session-cost-research > session-cost-research.json

导出重新验证每个原始 gzip/正文哈希、长度、schema、身份、页码连续性、所有页面
meta 完全一致及末页少于500条。只有非空且完整的批次进入 `complete_batches`。
不同查询分组不合并。每组同时保留 `latest_attempt` 和 `latest_complete_batch_id`；
若新批失败而旧完整批存在，`last_complete_is_older_attempt=true`，不冒充当前新鲜数据。
没有完整批次时导出空列表，不把缺失变0。使用者应保留 manifest 的源日/抓取日/
批次ID，不能自行把不同批次扁平拼为同一截面。该视图不代表完整UTC日用量。

此次没有增加 API 请求/重试、改变450请求预算、删除历史或放宽 Action 失败门禁。
因此源站持续跨页版本不一致时 Action 仍可失败，但原始片段与其标签均可追溯。

首次上线仅新增10月28日、29日两个已核验批次的派生标签；两批均为跨页版本不一致，
不进入完整研究视图。其他旧日期在下次正常计划运行结束时自动生成索引；离线研究
导出本身也会直接从全部本地 attempts/raw 重验，不依赖标签是否已经落盘。

### 已知快照不一致的限定警告（2026-10-30）

仅 session-cost 的 snapshot_changed_during_pagination 可申请警告：
本轮任务记录须匹配 checkpoint，全部分页原始体和压缩包 SHA 重验通过，
版本索引必须与重新计算结果完全一致，且唯一问题为跨页快照不一致。
其状态仍为 inconsistent / unconfirmed / research_eligible=false，不是完整数据。

采集器专用退出码 75 只是候选警告。工作流仍须成功提交并推送全部归档，
重新 fetch GitHub 并比较整个 data/datasets 树，确认没有未提交或未追踪数据，
再用当前 run-attempt lease 重新校验报告和隔离规则，才发出可见 warning。
旧报告、保存失败、身份/模式错误、其他源错误均不能通过。
HTTP 429 的正常 Retry-After 停止保留，但不会掩盖同轮其他错误。
原始档案和研究筛选规则保持不变，日报继续报告不完整批次。
本次未增加重试、请求预算或更改定时计划。

### Bounded Git persistence retries (2026-11-06)

Budget reservation and final archive pushes use `scripts/push-datasets.py`.
It makes at most three normal, non-force push attempts, waiting 10 then 30
seconds for recognized transient transport/server failures. Each attempt first
fetches the remote, including after an uncertain push result. Success requires
the intended commit to be reachable and the complete remote datasets tree to
match the committed local tree. Dirty data, remote divergence, permission/rule
rejections, unknown errors, or changed remote dataset content stop without
force, automatic rebase, or relaxing the collector quality gates. A command
exceeding the 180-second subprocess timeout fails safely rather than retrying.
The existing failure recovery artifact and final source-warning verification
remain in place. No request budget, data selection, or schedule is changed.

## 应用榜单假零值标记（2026-12-24）

源站在 2025-06-15 和 2025-07-15 返回的应用榜单用量全部为 0，trending 和
`rankings-daily` 则为空。这是源站缺失，不是真实零用量。

每次采集结束会从原始文件重新生成 `data/datasets/quality/app-rankings-zero-usage.json`：

* `days`：按源日期汇总。`known_source_gap` 为已核实，`suspected_source_gap` 需人工核实。
* `slices`：每个全零榜单的 `task_id`、查询参数、分页记录和 `research_eligible=false`。
* `unverified`：未通过完整性校验的榜单，不代表它们是零用量。

检查点中的 `complete` 只表示分页完整，**不表示用量有效**。做研究前必须按 `task_id`
剔除 `slices` 中的榜单，并按缺失值处理。原因、判定条件和验证见
[修改日志](change-log/2026-12-24-known-zero-usage-days.md)。
