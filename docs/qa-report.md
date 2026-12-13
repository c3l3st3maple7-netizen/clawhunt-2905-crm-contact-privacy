# 第三方 QA 记录（#2905 · S2-CRM-050）

对象：`bounty-work/poc-2905`（接手时的 58 用例版本）。
方法：读代码 + 在**专用 PostgreSQL 16.4 集群**（`127.0.0.1:55810`，SCRAM，`fsync=off` 的一次性集群）上重跑、
逐条对照工单范围与 `acceptance_criteria`、补边界与并发用例。下表是改动前真实存在的问题与处理。

## A. 与工单要求不符（必修）

| # | 问题（改动前） | 证据 | 修复 |
| --- | --- | --- | --- |
| A1 | 用例只覆盖“应授予”的组合：参数化来源是代码里的 `ROLE_PERMISSIONS`（35 例 = 5×7），`crm.contact.pii` 一格用例都没有；工单要求“`contact.yaml` 中每个组合都有用例、按该文件参数化” | `tests/test_contact_privacy.py` 的 `ACTIONS` 与 `ALL_ROLES`（读 `iam.ROLE_PERMISSIONS`） | 用例改为 `MATRIX.permissions` × 7 角色 = 42 个单元格，含“应拒绝”的一半；另有断言保证表不缺格不多格 |
| A2 | 权限表在 Python 里存了第二份（`iam.ROLE_PERMISSIONS`），和 YAML 各自演进；README 表格写 `ops_manager` 不能删除，而 YAML/代码允许 | `app/iam.py` vs `config/crm/permissions/matrix/contact.yaml` | 删除代码里的权限表，只保留角色词表；`allowed()`/`roles_for()` 直接读矩阵；README 表格改由脚本从 YAML 渲染 |
| A3 | `GET /duplicates` 用 `mode="detail"` 序列化 → 任何持有 `crm.contact.pii` 的角色都能通过“查重搜索”批量拿明文手机号/邮箱；工单要求把字段过滤接进查重候选 | `app/main.py::duplicates` 调 `serialize(..., mode="detail")` | 查重一律 `mode="list"`（只给脱敏值）；`test_duplicate_candidates_are_masked_for_every_role` |
| A4 | 没有 Alembic，任何一处都没有迁移；建表靠测试里的 `reset_schema()` 直接 `drop_all/create_all`。统一技术约定要求 Alembic，且平台靠 `alembic check` 判模型漂移 | 仓库无 `alembic/`、无 `alembic.ini` | 新增 `alembic/versions/0001_*`（唯一建表途径），测试 session fixture 用 `upgrade head` 建库、`downgrade base` 收尾；CI 跑 `upgrade head` + `check` |
| A5 | `DATABASE_URL` 有硬编码兜底 DSN（含密码），违反“配置与密钥只从环境变量读取” | `app/models.py::DATABASE_URL = os.environ.get(..., "postgresql+psycopg://postgres:poc_local_pw@...")` | 无默认值，缺省抛 `ConfigurationError`；`.env.example` 说明；`test_database_url_is_required` |

## B. 安全与数据完整性缺陷

| # | 问题（改动前） | 触发方式 | 修复 |
| --- | --- | --- | --- |
| B1 | `wechat_openid` 无唯一约束，也没有行锁：两个 service 调用并发给**不同**联系人绑同一个 openid 时都成功，一个微信身份对应两条联系人 | 两个请求同时 `SELECT`（都看不到对方未提交的行）→ 都 `UPDATE` | DB 唯一约束 `(org_id, wechat_openid)` + `SELECT ... FOR UPDATE` + `IntegrityError` → 409 `openid_already_bound`；`test_concurrent_binds_for_one_openid_leave_exactly_one_binding` 用两个线程实跑，断言 `[200, 409]` 且库里只有 1 条绑定 |
| B2 | 调用方判断依赖客户端头 `X-Client-Kind`，且逻辑写反：`kind=user` + service 主体会被 403 `user_token_cannot_act_as_service`（service 连读都读不了），而任何用户把该头写成 `service` 就能走到绑定逻辑里 | 改一个请求头 | 调用方类型改为令牌属性 `Principal.token_kind`，`__post_init__` 强制“service 角色 ↔ service 令牌”同时出现；头不再参与判断（`test_a_spoofed_client_kind_header_grants_nothing`） |
| B3 | 删除联系人不清 `wechat_openid`：成员删除后其微信身份永久占位，新联系人无法绑定；加上 B1 的约束后还会变成“删了也不能再用” | 删除后重新绑定 | 软删同时清 `openid`；`test_deleting_a_contact_releases_the_openid` |
| B4 | 合并联系人会丢掉来源的联系人绑定 | 合并已绑定联系人 | 目标未绑定时继承来源绑定（先释放来源再写目标，避免事务内撞唯一约束）；`test_merge_moves_the_binding_to_the_surviving_contact` |
| B5 | `PATCH` / `POST` 不禁止未知字段：客户端传 `site_id`、`org_id` 会被静默忽略，既不报错也不生效 | 附带范围字段的请求 | `model_config = ConfigDict(extra="forbid")` → 422；`test_update_does_not_touch_scope_columns`、`test_patch_rejects_unknown_fields` |
| B6 | 手机号/邮箱不规范化：`138-0000-1234` 与 `13800001234` 查重查不到，邮箱大小写也会漏 | 带格式的号码入库后查重 | 写入时手机号只留数字、邮箱转小写；查重参数同样规范化；`test_mobile_and_email_are_stored_canonically`、`test_patch_normalises_too` |
| B7 | 审计只写 `action`，无法回答“改了哪几个字段”；若为了回答再去存值，就把 PII 写进了审计表 | 更新后查历史 | `changed_fields` 只存字段名；`test_update_records_field_names_but_not_values` 断言值不出现在审计里 |

## C. 正确性 / 可用性缺陷

| # | 问题（改动前） | 修复 |
| --- | --- | --- |
| C1 | 列表先全表取回再在 Python 里切片，`total = len(rows)`：联系人一多就是内存与延迟问题 | `count(*)` + `offset/limit` 下推到 SQL；`test_pagination_slices_the_same_rows` |
| C2 | `q` 直接把用户输入拼进 `ilike`：输入 `%` 或 `_` 等于“匹配全部”，可用于探测全量数据 | 转义 `\`、`%`、`_` 并 `escape="\\"`；`test_name_filter_matches_and_escapes_wildcards` |
| C3 | 越范围/不存在都用 404 是对的，但 `apply_contact_scope(mode="write")` 分支没有任何调用方（死代码），真正的写入限制在另一处，规则分成两半 | 去掉 `mode` 参数，写入边界收敛到 `can_write_contact()`；`test_write_scope_boundaries_match_the_matrix` |
| C4 | `serialize()` 里 `pii and not (mode == "list" and rule["list_always_masked"])` 的第二段永假——`list_always_masked` 开关实际上没有任何作用 | 明文只在“详情 + 允许”时加入；矩阵开关由 `contact_view` 按 `mode` 判定，`test_list_is_masked_for_every_role` 覆盖全部 7 角色 |
| C5 | 空 `PATCH {}` 会写一条 `updated` 审计但没有变更；`history` 无上限；`limit`、`page_size`、页码都不校验 | 空体 → 422 `empty_patch`；`history?limit=1..200`；`page_size=1..100`、`page>=1`；对应用例见 `test_api_contracts.py`、`test_audit_history.py` |
| C6 | `mask_email("@example.com")` 返回 `***@example.com`（把域名当成已脱敏结果），无 `@`、空串的处理分散 | 局部/域名任一为空 → `***`；`test_masking.py` 15 例覆盖退化输入 |
| C7 | 导入 `app.models` 即建 engine，任何工具（例如只想读矩阵渲染文档）都必须先有 DSN | engine 改为首次使用时创建（`get_engine()`），导入不再需要 DSN |
| C8 | 没有 `alembic`、`healthz`、OpenAPI 契约测试；未知 UUID 段、405、401（缺头/空头/未知用户）都没有用例 | 补齐 `test_api_contracts.py`、`test_migration.py`、`test_hardening.py` |

## D. 保留的设计取舍（写进 README，便于验收方判断）

1. **查重候选对任何角色都脱敏**：工单只说“列表一律脱敏”，但查重是搜索形状，若按详情规则返回明文，会变成批量拉取手机号的捷径。
2. **服务主体可以读到明文**（矩阵给了 `service` `crm.contact.pii`）：service 是后端集成身份，用于小程序端展示自己的信息；它不参与写联系人（除绑定）。
3. **同 org 内企业归属错误返回 403 而不是 404**：调用方本来就能看到该行（在同一 site 范围），403 说明“这行不归你管”；跨 org 仍然 404。
4. **删除释放 `openid`**：软删的联系人不应继续占用微信身份；如需保留绑定关系，应改成归档而不是删除。
5. **`X-User-Id` 只是 S2-IAM 桩的接缝**：不传 `users` 的实例对所有联系人接口返回 401（安全默认），生产替换点写在 README §10。

## E. 复跑方式

```sh
sh scripts/pg_start.sh
export DATABASE_URL=postgresql+psycopg://postgres:poc_local_pw@127.0.0.1:55810/qa_2905
python -m alembic upgrade head && python -m alembic check
python -m ruff check --force-exclude crm tests alembic
python -m mypy crm tests
python -m pytest -q --cov=crm --cov-report=term-missing
```

结果：240 passed，ruff 0，mypy 0，`alembic check` 无漂移，覆盖率 98%。
