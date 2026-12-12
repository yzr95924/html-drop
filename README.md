# agent-html-drop

常驻 HTTP daemon，让本机 agent（Claude Code / OpenCode）用单文件客户端 `html-drop` 把自包含
HTML（`yzr-md-to-html` 等工具的产物）推到远端 nginx server，同时提供一个 HTML 管理页供人浏览 /
预览 / 删除 / 复制公开 URL。

## 形态

```mermaid
flowchart LR
    agent["本机 agent<br/>Claude Code / OpenCode"] -- "html-drop push<br/>HTTPS + Bearer" --> nginx
    browser["浏览器（人）"] -- HTTPS --> nginx
    subgraph server["远端 nginx server"]
        nginx["nginx<br/>终结 TLS / 纯反代"] --> daemon["agent-html-drop daemon<br/>127.0.0.1:8765"]
        daemon --> docroot[("docroot/")]
    end
```

- **daemon 监听 `127.0.0.1` only**：由 nginx 在前面 HTTPS 反代并终结 TLS
- **单进程 stdlib `http.server.ThreadingHTTPServer`**：无第三方运行时依赖
- **agent 入口是单文件客户端 `client/html-drop.py`**：stdlib only，走 HTTP API 上传 / 列表 / 删除

## Docker 部署

镜像发布在 `ghcr.io/yzr95924/agent-html-drop`（多架构 linux/amd64 + linux/arm64）。
仓库提供两个 Compose 文件：

- `docker-compose.yaml`：生产形态。TLS 由边缘 nginx 终结，daemon 只绑定
  `127.0.0.1:8765`，批注 cookie 强制 `Secure`。
- `docker-compose.demo.yaml`：本机 / 内网 demo。纯 HTTP、端口对其他机器开放，
  仅用于可信网络。

### 生产部署

生产环境需要已有的 HTTPS nginx。daemon 自己服务 `/files/*`，nginx 只做反代。

```bash
# 1. 写 .env。含 $ 的密码必须用单引号包住，避免 Compose 插值改写
cat > .env <<'EOF'
AGENT_HTML_DROP_PASSWORD='your-personal-password'
PUBLIC_BASE_URL=https://notes.example.com
EOF
chmod 600 .env

# 2. 启动（根 Compose 只使用已发布镜像）
docker compose pull
docker compose up -d

# 3. 客户端使用同一个密码（输入不回显，也不进入命令历史）
export AGENT_HTML_DROP_URL=https://notes.example.com
read -r -s AGENT_HTML_DROP_TOKEN
export AGENT_HTML_DROP_TOKEN

# 4. 取 nginx 反代片段，贴进现有 HTTPS server block，reload
docker compose exec agent-html-drop agent-html-drop nginx-config
```

生产默认值：`ALLOW_INSECURE_ANNOTATIONS=0`、`ANNO_SESSION_MAX_AGE=1800`。
`.env` 不要提交；仓库已忽略它。密码含单引号时，改用随机十六进制密码，避免 shell
与 Compose 的引号解析差异。

### 本机 demo

```bash
printf 'AGENT_HTML_DROP_PASSWORD=%s\n' "$(openssl rand -hex 32)" > .env
docker compose -f docker-compose.demo.yaml up -d --build
```

打开 `http://localhost:8765`。同网段设备访问时，把 `.env` 的
`PUBLIC_BASE_URL` 设为 `http://<局域网 IP>:8765`，需要改端口时再设
`AGENT_HTML_DROP_PORT`。

> **demo 不是生产形态**：密码和 session cookie 明文传输，且网络内任何人都能访问。
> 公网或不可信网络请使用根 `docker-compose.yaml`，并在前面架 nginx。

数据与卷（备份 / 迁移就靠这两个目录）：

| 卷 | 容器路径 | 宿主路径 | 用途 |
| --- | --- | --- | --- |
| docroot | `/data/docroot` | `./data/docroot` | HTML + 批注，备份目标 |
| config | `/data/config`（对应 `…/agent-html-drop/config.toml`） | `./data/config` | daemon 配置，`0600`；管理密码不写入此卷 |

迁移到另一台机：复制 `./data/`、`docker-compose.yaml` 和 `.env`。`.env` 不在 `./data/` 中，需要单独迁移。

> **uid 对齐**：容器以非 root（uid 1000）运行。若宿主 `./data/` 所有者不是 uid 1000，
> 写 docroot/config 会权限拒绝。执行 `chown -R 1000:1000 ./data`，或在 compose 里覆盖 `user:`。
>
> **`docker exec` 不走 ENTRYPOINT**：跑子命令要用镜像里的 wrapper，即
> `docker compose exec agent-html-drop agent-html-drop <subcommand>`（service 名与命令名各出现一次）。
>
> 容器冒烟测试：`bash scripts/docker-smoke.sh`（需要 docker）。

容器起来后，把客户端装到本机（agent 机器不在这个 repo 里时，`scp` 这一个文件过去就行）：

```bash
# 客户端是 repo 里的单文件（stdlib only），拷到 PATH 即可
cp client/html-drop.py ~/.local/bin/html-drop
chmod +x ~/.local/bin/html-drop

# 两个环境变量（写进 shell rc）。密码输入不回显，也不进入命令历史
export AGENT_HTML_DROP_URL=https://<origin>
read -r -s AGENT_HTML_DROP_TOKEN
export AGENT_HTML_DROP_TOKEN
```

用法：

```bash
html-drop push file.html                # 上传 + 打印公开 URL（同名默认覆盖）
html-drop push file.html --no-clobber   # 同名时 409，不覆盖
html-drop ls                            # 列表
html-drop url file.html                 # 只算公开 URL（文件可以还不存在）
html-drop rm file.html                  # 删除
html-drop annotations file.html         # 读批注
html-drop annotation-rm file.html <id>  # 删批注
```

配合 `yzr-md-to-html`：

```bash
# 1. 生成 HTML（agent shell）
yzr-md-tohtml file.md > /tmp/file.html

# 2. 上传——客户端流式计算 sha256，字节不进 LLM context
html-drop push /tmp/file.html
# → https://<origin>/files/file.html
```

客户端默认覆盖同名文件；管理密码只从环境变量读，不出现在命令行里。

## 命令一览

服务端（daemon 运维）：

```bash
agent-html-drop init [--force]                  # 创建 config + 生成 token
agent-html-drop serve [--config PATH]           # 前台启动 daemon
agent-html-drop token show                      # stdout 明文 token
agent-html-drop token rotate                    # 重生成（daemon 需重启才生效）
agent-html-drop config show                     # 打印 config（token 掩码）
agent-html-drop config path                     # 打印 config 路径
agent-html-drop config edit                     # $EDITOR 打开 config
agent-html-drop nginx-config [--write [PATH]]   # 反代片段到 stdout / 文件
agent-html-drop status                          # config / token / docroot 状态
```

客户端（agent 机器）：`push` / `ls` / `rm` / `url` / `annotations` / `annotation-rm`，见上文客户端一节。

## 管理密码

Docker 部署以 `AGENT_HTML_DROP_PASSWORD` 为唯一管理密码。密码覆盖 `config.toml` 中的旧
token，不写入配置文件，也不打印到启动日志。允许使用个人密码；公开内容为主的低敏感度
场景可以接受这种便利。修改 `.env` 后执行 `docker compose up -d --force-recreate`，
旧密码和已有批注 cookie 同时失效。

```bash
# 查看实际生效的密码（会明文输出）
docker compose exec agent-html-drop agent-html-drop token show

# 环境变量管理时拒绝轮换，避免 config.toml 与运行时密码不一致
docker compose exec agent-html-drop agent-html-drop token rotate

# 查看密码来源，不输出密码
docker compose exec agent-html-drop agent-html-drop status
```

非 Docker 部署继续使用 `config.toml` 中的 token：

```bash
agent-html-drop token show
agent-html-drop token rotate
```

客户端仍使用 `AGENT_HTML_DROP_TOKEN` 作为变量名，值就是管理密码。`token show` 会把完整
密码显示在终端输出或录屏中，查看时注意周围环境。

## Docker 常用命令

集中在这一节，避免翻各处凑。**`compose exec` 一定要写两遍 `agent-html-drop`**（service 名 + 命令名），这是 exec 不走 ENTRYPOINT 的代价。

```bash
# —— 起停（demo 在每条 compose 命令后加 -f docker-compose.demo.yaml）——
docker compose pull                # 拉取固定版本镜像
docker compose up -d               # 启动 / 更新到 .env 和镜像状态
docker compose restart             # 重启容器（卷 / config 保留）
docker compose down                # 停 + 删容器（卷 ./data 保留）
docker compose down --volumes      # 只清 Compose 匿名卷；bind mount 的 ./data 仍保留
rm -rf ./data                      # 警告：这才真正删除 config 和所有 HTML

# —— 从当前源码构建生产镜像（替代 GHCR 版本）——
docker build -t ghcr.io/yzr95924/agent-html-drop:0.5.0 .
docker compose up -d

# —— 状态 / 日志 ——
docker compose ps                  # 容器状态
docker compose logs -f --tail 50   # 实时跟踪最近 50 行
docker compose logs agent-html-drop  # 只看 daemon 输出

# —— 取凭据 / 片段 ——
docker compose exec agent-html-drop agent-html-drop token show     # 明文管理密码
docker compose exec agent-html-drop agent-html-drop config show    # masked config token
docker compose exec agent-html-drop agent-html-drop nginx-config   # nginx location 块
docker compose exec agent-html-drop agent-html-drop status         # config/token/docroot 状态

# —— 调试 / 验证 ——
docker compose exec agent-html-drop sh                             # 进容器 shell
docker compose exec agent-html-drop ls -la /data                   # 看持久化卷
bash scripts/docker-smoke.sh                                       # 冒烟：上传 / 批注写 / 重启 / 换密码
```

**常见踩坑**

- 容器跑一会变 `Restarting`：v0.1.0 之前有此 bug，已修复；升级镜像即可。
- `exec` 报 "executable file not found"：写漏了第二个 `agent-html-drop`。
- 改了 `docker-compose.yaml` 但没生效：要 `docker compose up -d`（不是 `restart`）。
- `data/` 权限拒绝：容器以 uid 1000 跑，`chown -R 1000:1000 ./data` 对齐。

服务控制（用户级，无 sudo / systemd 依赖）：

```
docker compose start|stop|restart|ps                # 或 docker compose down / up -d
```

> 管理页默认只读：`GET /` 和 `GET /api/files` 都不鉴权。`DELETE /api/files/<name>`
> 接受 Bearer（客户端 / 运维）或批注模式下的 session cookie + CSRF；`GET /api/nginx-config`
> 与 `PUT /files/<name>` 只接受 Bearer。管理密码只在进入批注模式的弹框里输入，不进
> localStorage。

## 文件命名 / 大小 / 覆盖规则

- **文件名 regex**：`^[A-Za-z0-9._-]+\.html$`（大小写不敏感匹配 `.html`），≤ 200 字符
- **大小**：默认上限 50 MB（`config.max_file_size` 可调）
- **同名上传**：`html-drop push` 默认覆盖；带 `--no-clobber` 时 409
- **公开 URL**：`<config.public_base_url>/files/<name>`（`public_base_url` 为纯 origin）

## 设计文档

- 设计：`docs/design.md`
- 任务书：`docs/tasks.md`

## 发布新版本（维护者）

发布流水线：push 一个 `v*` tag，GitHub Actions 先在 Python 3.12 跑全量 pytest，再对本地
构建镜像执行 pre-publish smoke（上传、批注写、重启、密码轮换）；全部通过后才 buildx 推送
多架构镜像到 `ghcr.io/yzr95924/agent-html-drop`，最后对已发布 tag 再跑一次 post-publish smoke。
详见 `docs/design.md` §16 / `.github/workflows/release-image.yml`。

```bash
# 1. 确保所有变更已 commit + push 到 master
# 2. 打语义化版本 tag
git tag v0.5.0
git push --tags

# 3. 看 CI：https://github.com/yzr95924/agent-html-drop/actions/workflows/release-image.yml
# 4. Git tag v0.5.0 → 镜像 tag 0.5.0, 0.5, latest, sha-<short>
#    全部指向同一 manifest list（多架构自动挑）
```

**首次发布**：GHCR 包默认创建为 private。push 后去
<https://github.com/yzr95924/agent-html-drop/settings/packages> 改成 public，
否则别人 `docker pull` 不到。

**失败回滚**：如果 smoke 失败但镜像已推，workflow 标红，镜像仍留在 GHCR。手动到包页面删
坏 tag 或发一个 patch 版本覆盖；不要自动删，避免误删正在用的版本。

## 测试

```bash
pytest                    # 全量
pytest tests/test_cli.py -v
```

测试隔离：autouse fixture 把 `~/.config/agent-html-drop/` 重定向到 tmp，并在每个测试结束
校验真实配置目录 mtime 未变，详见 `tests/conftest.py`。

## 局限性

- 不管 nginx 配置、不 reload、不写证书：daemon 只产生反代片段模板，用户自己安装
- 不做 mTLS / OAuth（单 Bearer 静态管理密码）
- 不做多 docroot / 多租户
- 不存元数据库（title 从 HTML 解析，mtime/size 从 `stat` 取）
- daemon 保活由 Docker 负责（`docker-compose.yaml` 里 `restart: unless-stopped`）
- 管理页默认只读：文件列表、预览、复制公开 URL 在浏览器完成；上传只能通过
  `html-drop` 客户端，删除只在批注模式下出现。
- 文件列表可以收起；文档自带大纲时，预览工具栏会出现“大纲”开关。
- 文件搜索只按文件名即时过滤，不搜索标题或正文。

## 批注（可选）

管理页支持浏览器侧批注：选中 iframe 中的文本，填评论，提交。批注不影响原始 HTML
文件（`.html` 与 `.meta` 严格分离），所以可以放心反复修改设计稿，批注留档。

启用方式：

1. 打开一篇文档，在预览工具栏依次点“更多”和“批注”，输入管理密码后进入。
2. 选中文本，在弹出的评论输入框中填写并提交。批注高亮（`<mark>`）自动注入到 iframe。
3. 退出批注模式：在“更多”中点“退出批注”。cookie 30 分钟自动过期。

agent 视角：

- `html-drop annotations <name>`：读取某文件的全部批注（`--json` 输出结构化字段）
- `html-drop annotation-rm <name> <id>`：删除某条，用于清理 spam 或已解决的批注
- **不开放**新增批注给 agent（写批注由浏览器发起）

安全模型：

- 浏览器写批注走短期 session cookie（30 分钟，HttpOnly / Secure / SameSite=Lax）
- session cookie 只携带随机 nonce、过期时间和签名，不携带管理密码
- agent 上传 HTML 走 Bearer，值是同一份管理密码
- 浏览器进入批注模式后可以删除 HTML（cookie + CSRF），没有上传接口
- 两条路径权限分离：agent 无批注写接口，浏览器无 HTML 上传接口
- nginx 模板默认带 `limit_req` 防 `/api/auth` 暴力穷举
