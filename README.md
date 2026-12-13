# S2-CRM-050 会员空间平台 · 联系人隐私字段权限：明文手机号可见范围与绑定接口调用方限制

FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL 16。为联系人对象建立**权限矩阵、数据范围、隐私字段可见性与微信绑定调用方限制**。

- **矩阵是唯一事实来源**：`crm/permissions/matrix/contact.yaml`。接口里不写死任何角色判断，`pytest` 也按该文件参数化生成用例（6 个权限 × 7 个角色 = 42 个组合单元格，全部有用例）。
- **隐私字段只在一种形状里出现明文**：详情接口 + 持有 `crm.contact.pii` 且落在 `pii_scope` 边界内；列表、查重、历史、masked 一律只给脱敏值，响应里连 `"mobile": null` 都不出现。
- **微信绑定只认 service 令牌**：调用方类型来自已验证的令牌（`Principal.token_kind`），不读客户端可伪造的请求头；用户令牌（含 org_admin）一律 403 `service_caller_only`。
- **测试规模**：240 个用例，全部跑在真实 PostgreSQL 16.4（TCP + SCRAM）上，覆盖率 98%。

## 0. 目录

```
crm/
  permissions/matrix/contact.yaml   # 权限矩阵（唯一事实来源）
  permissions/loader.py             # 加载 + 结构校验（坏矩阵直接报错，不会静默放宽）
  permissions/__init__.py           # apply_contact_scope / can_read_pii / can_write_contact / contact_view
  api/deps.py                       # 身份解析（S2-IAM 桩的接缝）与权限依赖
  api/contacts.py                   # 联系人接口
  iam.py                            # Principal（roles / site_ids / token_kind）
  models.py                         # crm_contact / crm_stub_company / crm_contact_history
  db.py config.py errors.py main.py
alembic/versions/0001_*.py           # 唯一建表途径；CI 跑 upgrade head + alembic check
tests/                              # 矩阵参数化用例 + 隐私/范围/写入/绑定/审计/迁移
scripts/                            # pg_start.sh · pg_stop.sh · test.sh · matrix_table.py
```

## 1. 运行与测试

```sh
# 1) 准备一个一次性 PostgreSQL 16 集群（脚本会建库、设密码、只监听 127.0.0.1）
sh scripts/pg_start.sh            # 默认 127.0.0.1:55810 / qa_2905

# 2) 跑全部门禁：迁移 → 迁移漂移检查 → ruff → mypy → pytest
export DATABASE_URL=postgresql+psycopg://postgres:poc_local_pw@127.0.0.1:55810/qa_2905
sh scripts/test.sh                # 等价于下面五条
python -m alembic upgrade head
python -m alembic check           # No new upgrade operations detected.
python -m ruff check --force-exclude crm tests alembic
python -m mypy crm tests
python -m pytest                  # 240 passed

# 3) 起服务（S2-IAM 桩留空时所有联系人接口返回 401，这是安全默认）
uvicorn crm.main:app --port 8000
```

- **配置只从环境变量读**：`DATABASE_URL` 必填，代码里没有任何默认 DSN（避免把开发库当成生产库连接）。缺省时导入即报 `ConfigurationError`，不会带着一句“连不上”跑到运行时。
- **依赖安装**：`pip install -e '.[dev]'`（`pyproject.toml` 里 `fastapi / sqlalchemy / psycopg / alembic / pyyaml`，dev 额外 `pytest / pytest-cov / ruff / mypy / httpx`）。
- **CI**：`.github/workflows/ci.yml` 用 `postgres:16` service 容器从空库跑 `alembic upgrade head` → `alembic check` → ruff → mypy → pytest（覆盖率下限 90%）。

## 2. 权限矩阵（`crm/permissions/matrix/contact.yaml`）

| 权限 | org_admin | ops_manager | account_manager | sales | finance | viewer | service |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `crm.contact.read` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| `crm.contact.write` | ✔ | ✔ | 限负责企业 | — | — | — | — |
| `crm.contact.delete` | ✔ | ✔ | — | — | — | — | — |
| `crm.contact.merge` | ✔ | ✔ | — | — | — | — | — |
| `crm.contact.pii` | ✔ | ✔ | 限负责企业 | — | — | — | ✔ |
| `crm.contact.wechat_bind` | — | — | — | — | — | — | ✔ |

上表由 `PYTHONPATH=. python3 scripts/matrix_table.py` 直接从 YAML 渲染，文档不会和矩阵漂移。YAML 里另有四段规则：

```yaml
pii_scope:   { full_roles: [org_admin, ops_manager, service], account_manager_scope: own_company, own_company_field: owner_user_id }
write_scope: { all_roles: [org_admin, ops_manager], owner_bound_roles: [account_manager] }
wechat:      { binding_callers: [service], user_token_status: 403, user_token_error: service_caller_only }
scope:       { bypass_roles: [org_admin], site_column: site_id, unaffiliated_contacts_follow_site: true, out_of_scope_status: 404 }
```

**加载即校验**：角色名必须属于 IAM 词表、权限名必须属于接口真正使用的 6 个、`field_rules` 两个字段齐全、`write_scope`/`binding_callers` 必须是 `write`/`wechat_bind` 的子集、状态码必须是 4xx/5xx。写错一个角色名会立刻 `MatrixError`，不会静默地“谁都没权限”或“谁都放过去”。

**用例怎么生成**：`tests/support.py` 用 `MATRIX.permissions` × IAM 的 7 个角色生成 42 个 `(权限, 角色)` 单元格，`tests/test_permission_matrix.py` 对每个单元格执行该权限的代表性动作，并按矩阵断言“应授予 / 应拒绝”。`test_ac1_case_list_is_the_whole_matrix_table` 反过来断言这张表既不缺格也不多格——新增权限时忘记加用例会直接失败。

## 3. 数据范围

- 只看本 `org_id`，且 `deleted_at is null`、`merged_into_id is null`。
- 再看 `site_id in user.site_ids`；矩阵 `scope.bypass_roles`（org_admin）不受场地限制。
- **未关联企业的联系人按其自身 `site_id` 判断**（没有“无企业就看全部”的分支）。
- 越范围一律 **404 `contact_not_found`**（不区分“不存在”和“不属于你”，避免用 403 探测 uuid 是否存在）。
- 同 org 内、但企业由别人负责时，写入返回 **403 `company_not_assigned`**：进不了该行的人看不到 403，能看到 403 的人已经有权知道这一行存在。

## 4. 隐私字段可见性（明文手机号 / 邮箱）

| 场景 | 响应 |
| --- | --- |
| 详情 + 有 `crm.contact.pii` + 在 `pii_scope` 内 | `mobile`、`email` 明文 + `mobile_masked`、`email_masked` |
| 详情 + 无权限 / account_manager 但企业不是自己负责 / 联系人无企业 | 只有 `mobile_masked`（`138****1234`）、`email_masked`（`r***@example.com`），**不含明文字段** |
| 列表（任何角色，含 org_admin、service） | 只有脱敏值 |
| 查重候选 `GET /duplicates` | 只有脱敏值（搜索框不能变成批量拉明文的通道） |
| 历史 `GET /{id}/history` | 只有动作、操作人、变更字段名；没有任何值 |
| `GET /{id}/masked` | 永远脱敏，另带 `pii_permission` 表示调用方是否有 PII 能力 |

`contact_view()` 是唯一出口：明文字段是在“详情形状 + 允许”时**加进去**的，否则键不存在。这样 `"mobile": null` 这种“字段在、值空”的模糊状态从不出现，前端也无法把 null 当明文处理。

值规范化（写入时）：手机号去掉空格/横杠/括号只留数字，邮箱去空白并转小写——查重才有意义（`138-0000-1234` 与 `13800001234` 是同一个号码）。脱敏只取数字后 3+4 位，输入里有 `+86` 时保留前 3 位（`861****1234`）。

## 5. 微信绑定 / 解绑的调用方限制

| 规则 | 结果 |
| --- | --- |
| service 令牌（`token_kind=service` 且持有 `crm.contact.wechat_bind`） | 200 |
| 用户令牌，**包括 org_admin** | 403 `service_caller_only` |
| 非 service 角色伪造 `X-Client-Kind: service` 头 | 仍 403 `service_caller_only`（头不参与判断） |
| 已绑定再绑定 | 409 `already_bound` |
| 同一个 `openid` 绑到第二个联系人 | 409 `openid_already_bound`（DB 唯一约束 `(org_id, wechat_openid)` 兜底，并发下也只有一个成功） |
| 越范围 / 不存在的联系人 | 404 `contact_not_found` |
| 解绑 | 200；幂等，重复解绑仍 200 |
| 删除联系人 | 释放 `openid`（软删同时清列），该微信身份可以重新绑定 |
| 合并联系人 | 目标未绑定且来源已绑定时，绑定随合并迁移到目标 |

调用方类型放在 `Principal.token_kind`：生产由 S2-IAM 中间件从验签后的 JWT（或 API key scope）解析，客户端传什么都没用。

## 6. 写入规则与审计

- 增改：`org_admin`、`ops_manager` 全量；`account_manager` 仅限 `company.owner_user_id == 本人` 的企业，未关联企业的联系人对其不可写。
- 删除与合并：仅 `org_admin`、`ops_manager`。删除是软删（`deleted_at`），行仍在库里可追溯。
- 校验：请求体 `extra="forbid"`（`org_id`、`site_id` 等范围列不能被客户端改写）；手机号 5~20 位数字/`+-()`/空格，邮箱必须含 `@` 与域名；`PATCH` 空体 → 422 `empty_patch`。
- 审计表 `crm_contact_history` 追加写：`created / updated / deleted / merged_out / merged_in / wechat_bound / wechat_unbound`，`changed_fields` 只记录**字段名**（如 `email,mobile`），不记录值；`reason` 存业务原因。

## 7. 接口与错误码

| 方法 | 路径 | 需要的权限 | 成功 |
| --- | --- | --- | --- |
| GET | `/api/crm/contacts` | `read` | 200（`items/total/page/page_size`，`q` 支持姓名模糊、`company_id` 过滤） |
| POST | `/api/crm/contacts` | `write` | 201 |
| GET | `/api/crm/contacts/duplicates?mobile=|email=` | `read` | 200（脱敏） |
| POST | `/api/crm/contacts/merge` | `merge` | 200（返回目标联系人） |
| GET | `/api/crm/contacts/{id}` | `read` | 200（按 PII 规则） |
| PATCH | `/api/crm/contacts/{id}` | `write` | 200 |
| DELETE | `/api/crm/contacts/{id}` | `delete` | 200（软删） |
| GET | `/api/crm/contacts/{id}/history` | `read` | 200（`limit` 1~200） |
| GET | `/api/crm/contacts/{id}/masked` | `read` | 200 |
| POST | `/api/crm/contacts/{id}/wechat-binding` | service 调用方 + `wechat_bind` | 200 |
| DELETE | `/api/crm/contacts/{id}/wechat-binding` | service 调用方 + `wechat_bind` | 200 |
| GET | `/healthz` | — | 200 |

错误统一为 `{"detail": {"error": "<code>", ...}}`：`unauthenticated`(401) `permission_denied`(403) `contact_not_found`(404) `company_not_found`(404) `company_not_assigned`(403) `site_out_of_scope`(403) `service_caller_only`(403) `already_bound`(409) `openid_already_bound`(409) `merge_same_contact`(422) `mobile_or_email_required`(422) `empty_patch`(422)。

## 8. 验收标准 1:1 对照

| # | 验收标准原文 | 实现机制 | 测试函数 | 结果 |
| --- | --- | --- | --- | --- |
| 1 | `contact.yaml` 中每个组合都有用例，pytest 全部通过 | 矩阵由 `loader.load_matrix()` 加载并校验；`tests/support.py` 用 `MATRIX.permissions` × 7 个角色生成 42 个单元格；`roles_for/allowed` 直接读矩阵，无第二份角色表 | `test_ac1_case_list_is_the_whole_matrix_table`、`test_ac1_matrix_cell_answers_as_declared`（42 例）、`test_ac1_write_granted_roles_change_the_contact`、`test_ac1_read_only_roles_cannot_mutate`、`test_ac1_delete_granted_roles_remove_the_contact`、`test_ac1_merge_granted_roles_move_the_fragment`、`test_matrix_contract.py`（12 例坏矩阵拒绝） | 通过 |
| 2 | `account_manager` 查看非自己负责企业的联系人详情时，响应中不出现明文手机号 | `can_read_pii()` 对 account_manager 要求 `company.owner_user_id == 本人`；`contact_view()` 无权限时不写明文键 | `test_ac2_detail_plaintext_follows_pii_scope`（7 角色）、`test_ac2_account_manager_cannot_read_another_managers_contact`、`test_ac2_account_manager_plaintext_for_own_company`、`test_account_manager_gets_masked_for_a_contact_without_company`、`test_list_is_masked_for_every_role` | 通过 |
| 3 | `org_admin` 用户令牌调用 `wechat-binding` 返回 403，service 调用方成功 | 调用方类型来自令牌（`Principal.token_kind`），绑定接口先判调用方再判权限；伪造 `X-Client-Kind` 头无效 | `test_ac3_org_admin_user_token_is_rejected`、`test_ac3_service_caller_binds_and_the_detail_reflects_it`、`test_every_non_service_role_is_rejected`（5 角色）、`test_a_spoofed_client_kind_header_grants_nothing` | 通过 |
| 4 | `viewer` 越场地读取联系人返回 404 | `apply_contact_scope()` 追加 `site_id in user.site_ids`，越范围统一 404 | `test_ac4_viewer_out_of_site_is_404`、`test_org_admin_is_not_limited_by_site`、`test_unaffiliated_contact_follows_its_own_site`、`test_whole_org_is_out_of_scope` | 通过 |

## 9. 测试结果

```
$ sh scripts/test.sh
postgres: PostgreSQL 16.4 on x86_64-pc-linux-gnu, compiled by gcc (Ubuntu 7.5.0-3ubuntu1~18.04) 7.5.0, 64-bit
Running upgrade  -> 0001, S2-CRM-050 initial schema: contact, its stub company and the contact audit trail.
No new upgrade operations detected.
All checks passed!
Success: no issues found in 26 source files
240 passed in 121.59s (0:02:01)
```

覆盖率（`pytest --cov=crm`，见 `docs/coverage.txt`）：**98%**（`crm/api/contacts.py` 99%、`permissions/loader.py` 96%、`permissions/__init__.py` 97%）。原始输出在 `docs/test-results.txt`。

第三方 QA 期间修掉的缺陷和取舍写在 `docs/qa-report.md`，其中 14 条是这次改动引入前的真实缺陷（例如用例只覆盖了“应授予”的组合、查重接口把明文透出、手机号/邮箱未规范化导致查重失效、无 `alembic` 迁移、`DATABASE_URL` 有硬编码兜底、对 `wechat_openid` 没有唯一约束导致并发双绑）。

## 10. 与其它工单的对接点

| 依赖 | 本单做法 | 换成真实实现时改哪里 |
| --- | --- | --- |
| **S2-IAM**（身份、角色、数据范围） | `crm/iam.py` 的 `Principal` + `StubDirectory`，用 `X-User-Id` 选桩用户 | `crm/api/deps.py::get_principal` 改为读 S2-IAM 中间件写入 `request.state.principal` 的验签结果；`Principal` 字段（roles/site_ids/token_kind）即契约 |
| **S2-CRM-010**（企业对象） | `crm_stub_company` 只保留 `name`、`owner_user_id`，够本单判断“自己负责的企业” | 换成真实企业表，`pii_scope.own_company_field` / 查询 `Company` 的位置 |
| 微信服务号 | 无外发调用，`openid` 由调用方给出 | 绑定回调签名校验加在 service 网关层，本单只负责权限与唯一性 |

未使用 Redis（本单无缓存/异步队列需求）；未引入任何会向境外发送数据的第三方 SDK。

## 11. 数据与保密

- 测试数据全部虚构（`陈瑞 / 13800001234 / rui.chen@example.com` 等），不含任何真实个人信息或企业信息。
- 交付物中不出现客户名称；本文档只描述通用权限模型。
- 仓库为公开仓库，代码与测试不包含任何密钥；`DATABASE_URL` 只从环境变量读取，`poc_local_pw` 仅用于一次性 QA 集群。
