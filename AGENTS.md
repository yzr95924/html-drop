# AGENTS.md

> **关键**：本文件里凡 `@path/to/file` 形式的引用（如 `@MEMORY/MEMORY.md`），都用 Read 工具按需
> 读取——它们与你**当前任务**直接相关。不自动展开 `@import` 的 agent 尤须手动执行，否则漏上下文。

## 项目定位

`agent-html-drop` 是一个常驻 HTTP daemon：让本机 AI coding agent
用单文件客户端 `html-drop`（`client/html-drop.py`）把 `yzr-md-to-html` 等产出的自包含 HTML
推到远端 nginx server，同时提供一个浏览器管理页（列表 / 预览 / 删除 / 复制公开 URL）
与可选的浏览器侧批注。

前身是 `yzr-agent-tools` 仓库里的 `html-mcp`，2026-08 独立成单工具仓库并更名。
2026-12 移除 MCP 入口（`/mcp` + capability 旁路），agent 侧改用单文件 CLI。

> **文档分层**：本文件承载 agent 工作上下文（规约 / 命令 / 架构）；**用户文档**（安装 /
> 快速上手 / 命令一览 / 局限性）见根 `README.md`。**设计文档**在 `docs/`（`design.md` +
> `tasks.md` + 决策日志）。

## 仓库规约

- **测试绝不能触碰真实的服务配置**（`~/.config/agent-html-drop/`——线上 daemon 的
  config.toml / token 就在那里）。`tests/conftest.py` 的 autouse fixture 强制：snapshot
  真实配置目录的 mtime，重定向 `paths.*` 到 tmp，测试结束后断言未变。
- **daemon 基线 Python 3.12**（与 Dockerfile 的 `python:3.12-slim` 一致），可用现代语法
  （`dict[str, str]` / `X | None` / walrus / `match`），但不要用 3.13+ 才有的语法。CLI 用
  stdlib `argparse`，无第三方运行时依赖。客户端 `client/html-drop.py` 是例外：它跑在 agent
  机器上，保持 Python 3.8+ 可跑（不用 3.10+ 语法）。
- **config TOML 必须透传未知字段**（`config.py` 读写往返不丢用户自定义键）。
- **原子写文件**。TOML 与 docroot 文件都先写 `.tmp` 再 `os.replace()`，永远不出现半写状态。
- **路径穿越防护**：所有文件名过 `^[A-Za-z0-9._-]+\.html$` regex，绝不拼接未校验的用户输入进路径。

<!-- ↓ 默认启用：repo-local 记忆管理（让多 agent 共用同一份 MEMORY/，而非各自私有 memory）。
     记忆跟 repo 走——本注释 + 以下规约 + 下方「跨会话记忆（索引）」段一律保留（R6）。 -->
- 跨会话需持久化的"为什么 / 边界规则"写入根目录 `MEMORY/`（`MEMORY.md` 是索引），**禁写** agent
  私有 memory——私有路径不随仓迁移 / 不进 git / 多 agent 各写各的会分裂成 N 份。
  - 完整 memory（设计决策 / 工作流约束）→ `MEMORY/<slug>.md`，带 frontmatter 三件套：
    `name`(=文件 slug) + `description`(≤200 字符事实摘要) + `metadata.type`(user|feedback|project|reference)
  - 短 memory（一句话事实）→ 直接写 `MEMORY.md` 索引行，不单独建文件

## 常用命令

```bash
# 容器化（2026-08-02 起为唯一种部署模式；详见 docs/design.md §15）。
# daemon 自服务 /files/*、nginx 退化为纯反代；TLS 在边缘 nginx 终结，容器内纯 HTTP。
printf 'AGENT_HTML_DROP_PASSWORD=%s\n' "$(openssl rand -hex 32)" > .env
docker compose -f docker-compose.demo.yaml up -d --build  # 本机 demo；生产用根 compose + 边缘 nginx
docker compose -f docker-compose.demo.yaml exec agent-html-drop agent-html-drop status
bash scripts/docker-smoke.sh                    # 容器冒烟（上传 / 批注写 / 重启 / 换密码，需 docker）

# 测试 — 需要 pytest + pytest-cov 自装（pip install --user pytest pytest-cov）。
# pyproject.toml 的 [tool.pytest.ini_options].pythonpath 已含 src/，
# 不需要 `pip install -e .` 也能 import agent_html_drop。
pytest
pytest tests/test_cli.py -v                   # 单文件
pytest --cov=agent_html_drop                  # 带覆盖率

# CLI 自身
agent-html-drop init                            # 初始化 ~/.config/agent-html-drop/,生成 bearer token
agent-html-drop serve                           # 前台启动 (Ctrl+C 停);生产建议 tmux / systemd 用户单元
agent-html-drop token show                      # 打印 token,配到客户端环境变量
agent-html-drop nginx-config                    # 打印 nginx 反代片段到 stdout
agent-html-drop nginx-config --write            # 写到 ~/.config/agent-html-drop/nginx.conf.example
agent-html-drop status                          # config / token / docroot 状态

# 客户端（agent 机器；单文件，见 client/html-drop.py）
# 只读 AGENT_HTML_DROP_URL / AGENT_HTML_DROP_TOKEN，不发 MCP。
html-drop push FILE                             # 上传 + 打印公开 URL（同名默认覆盖）
html-drop push FILE --no-clobber                # 同名时 409
html-drop ls / url / rm / annotations / annotation-rm
```

## 高层结构

```
src/
└── agent_html_drop/           # 常驻 daemon(单包)
    ├── cli.py                 argparse (init / serve / token / config / nginx-config / status)
    ├── __main__.py            python -m agent_html_drop 入口
    ├── _version.py            VERSION 字符串 (/api/health + CLI --version)
    ├── paths.py               XDG 路径解析 (~/.config/agent-html-drop)
    ├── config.py              TOML I/O + 透传未知字段 + validate_for_serve + 环境变量密码校验
    ├── auth.py                Bearer token 常量时间比较 + redact_token
    ├── auth_anno.py           批注 session cookie(30 分钟,不透明签名,HttpOnly/Secure/SameSite=Lax)
    ├── _legacy_storage.py     docroot 文件 CRUD (atomic write / 命名 regex / 路径穿越防护)
    ├── storage/               批注存储 (annotations.py,.meta 与 .html 严格分离)
    ├── server.py              http.server.ThreadingHTTPServer + 路由 + body 限流
    ├── api.py                 /api/files /api/nginx-config /api/health /api/auth /api/annotations + /files GET/PUT
    ├── nginx_config.py        assets/nginx.conf.template 渲染
    ├── ui.py                  ui/{index.html,style.css,app.js} 静态路由
    ├── _compat.py             TOML loader (stdlib tomllib) + 手写 dumper
    ├── assets/
    │   └── nginx.conf.template  nginx 反代片段(含 /api/auth limit_req + client_max_body_size)
    └── ui/                    管理页静态资源 (vanilla JS;批注模式状态机 + iframe <mark> 注入 + 选区→批注提交)

client/
└── html-drop.py               单文件客户端(agent 机器用;只读两个环境变量,不 import 服务端包)
```

### 形态要点

daemon 监听 `127.0.0.1:8765`（默认），由 nginx 在前面 HTTPS 反代 + 终结 TLS。同一进程暴露 4 类入口：

- `PUT /files/<name>` —— 客户端上传（Bearer + `Content-Length`，流式写盘 + 可选 `Content-SHA256`）
- `GET /` —— HTML 管理页（浏览器，只读；批注模式走 session cookie）
- `* /api/*` —— JSON API（管理页 + 客户端背后；写操作要 Bearer；`DELETE /api/files/<name>` 另接受 anno session cookie + CSRF；批注 `DELETE` 另接受 Bearer）
- `/files/*` —— `GET` 公开；经典模式 nginx 直接从 docroot 读取，**容器模式（§15.3.1）由 daemon 自服务**（流式 + 路径穿越防护），nginx 退化为纯反代

agent 入口：`client/html-drop.py`（`push` / `ls` / `rm` / `url` / `annotations` /
`annotation-rm`），只读 `AGENT_HTML_DROP_URL` / `AGENT_HTML_DROP_TOKEN`，直接打 HTTP API。
MCP 入口已于 2026-12 移除。

详见 `docs/design.md` / `docs/tasks.md`。

## 跨会话记忆（索引）

@MEMORY/MEMORY.md

## 注意事项

- 管理页**默认只读**；anno 模式下可删 HTML（anno session cookie + CSRF，见 `api._make_delete_file`），
  上传仍只走 `html-drop` 客户端（Bearer）；管理密码不进 UI、不进 localStorage、不进 cookie。
- Docker 的管理密码只来自 `AGENT_HTML_DROP_PASSWORD`；它覆盖 `config.toml` 的旧 token，
  不写入配置、不打印日志。修改密码后旧 Bearer 和批注 cookie 同时失效。
- 根 `docker-compose.yaml` 是生产默认（仅 loopback、HTTPS cookie）；纯 HTTP 的本机 /
  内网 demo 只能在 `docker-compose.demo.yaml`，不要把不安全默认改回根文件。
- 批注写路径（浏览器 session cookie）与 HTML 上传路径（agent Bearer）仍分离；
  agent 没有新增批注接口（写批注由浏览器发起），浏览器 HTML 写接口**仅限删除**
  （anno cookie + CSRF），无上传接口。
