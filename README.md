# html-drop

把本地 HTML 文件发布到自己的服务器，生成可直接分享的公开 URL。管理页提供浏览、预览和复制公开 URL，登录后可以删除文件并添加批注。

> 上传后的 HTML、文件列表和批注都可以公开读取，不要上传敏感内容。管理密码用于 `html-drop-client` 命令和浏览器登录。

## 工作方式

```mermaid
flowchart LR
    client["客户端<br/>html-drop-client"] -- "HTTPS + 管理密码" --> nginx
    browser["浏览器"] -- HTTPS --> nginx
    subgraph server["服务器"]
        nginx["nginx<br/>TLS 终结与反向代理"] --> daemon["html-drop-server<br/>127.0.0.1:8765"]
        daemon --> data[("data/")]
    end
```

生产 Compose 只把 daemon 发布到宿主 `127.0.0.1`。TLS 由现有 nginx 终结。daemon 使用 Python 标准库，无第三方 Python 运行时依赖；客户端是单文件脚本，也只依赖标准库。

访问权限：

- `html-drop-client` 命令：全部要求 `HTML_DROP_PASSWORD`，包括上传、读取和删除。
- 浏览器公开访问：管理页、文件列表、健康检查、HTML 和批注读取不需要密码。
- 浏览器登录：点文件列表上方的“登录”，输入管理密码换取短期 session cookie；登录后可删除 HTML、添加和删除批注。

## Docker 部署

仓库提供两份 Compose 配置：

- `docker-compose.yaml`：生产形态，要求外部 HTTPS nginx，批注 cookie 强制 `Secure`。
- `docker-compose.demo.yaml`：本机或可信内网试用，纯 HTTP，端口对其他机器开放。

### 生产环境

需要 Docker Compose、一个已配置 HTTPS 的域名和对应的 nginx server block。

```bash
# 1. 写 .env。含 $ 的密码必须用单引号包住，避免 Compose 插值改写
cat > .env <<'EOF'
HTML_DROP_PASSWORD='your-personal-password'
PUBLIC_BASE_URL=https://notes.example.com
EOF
chmod 600 .env

# 2. 拉取并启动
docker compose pull
docker compose up -d

# 3. 输出 nginx 反向代理片段
docker compose exec html-drop-server html-drop-server nginx-config
```

把输出整段贴进对应的 HTTPS server block。执行 `nginx -t` 后 reload。

`.env` 不要提交到 Git。密码只使用可打印 ASCII 字符，且不能含空格；密码含单引号时，改用随机十六进制密码。

### 本机 demo

```bash
printf 'HTML_DROP_PASSWORD=%s\n' "$(openssl rand -hex 32)" > .env
docker compose -f docker-compose.demo.yaml up -d --build
```

打开 `http://localhost:8765`。同网段设备访问时，把 `.env` 的 `PUBLIC_BASE_URL` 设为 `http://<局域网 IP>:8765`；需要改端口时设置 `HTML_DROP_PORT`。

demo 命令会覆盖仓库根目录的 `.env`。已有生产配置时，先备份或改用独立工作目录。demo 使用纯 HTTP，密码和 session cookie 明文传输，批注 cookie 默认有效 30 天。只适合可信内网。

## 安装客户端

客户端是单文件、零依赖的 Python 脚本，要求 Python 3.8+。装到 `~/.local/bin`（确保它在 `PATH` 里）。

本机有仓库时：

```bash
cp client/html-drop-client.py ~/.local/bin/html-drop-client
chmod +x ~/.local/bin/html-drop-client
```

没有仓库时，从 tag 下载（把 `v0.6.3` 换成你要用的版本）：

```bash
mkdir -p ~/.local/bin
curl -fsSL https://raw.githubusercontent.com/yzr95924/html-drop/v0.6.3/client/html-drop-client.py -o ~/.local/bin/html-drop-client
chmod +x ~/.local/bin/html-drop-client
```

然后设置两个环境变量（每个新 shell 都要设置）：

```bash
export HTML_DROP_SERVER_URL=https://notes.example.com
printf '管理密码: '
read -r -s HTML_DROP_PASSWORD
printf '\n'
export HTML_DROP_PASSWORD
```

所有 `html-drop-client` 命令都要求 `HTML_DROP_PASSWORD`，且值必须与服务端 `.env` 中的值一致。
只有浏览器访问管理页、公开 HTML 和批注读取时不需要密码。

常用操作：

```bash
html-drop-client push FILE [--name NAME] [--no-clobber]  # 上传并打印公开 URL
html-drop-client ls --json                              # 列出文件
html-drop-client url NAME                               # 计算公开 URL，不要求文件已存在
html-drop-client rm NAME                                # 删除服务器文件
html-drop-client annotations NAME --json                # 读取批注
html-drop-client annotation-rm NAME ID                  # 删除指定批注
```

参数：

- `FILE` 是本机 HTML 文件路径。
- `NAME` 是服务器上的 `.html` 文件名。
- `ID` 来自 `annotations --json` 的输出。

命令行为：

- `push` 默认覆盖同名文件；`--no-clobber` 在冲突时返回 409。
- Agent 优先使用 `--json` 获取稳定、结构化的输出。

## 管理页与批注

打开 `PUBLIC_BASE_URL` 对应的首页即可使用管理页。默认状态只读，可以浏览文件、预览内容、复制公开 URL。上传只能通过 `html-drop-client`；登录后文件行出现“删除”按钮，并可以写批注。

登录并批注：

1. 点文件列表上方的“登录”，输入管理密码。
2. 在 iframe 中选中文字，填写评论并提交。
3. 点“退出登录”回到只读。

批注保存在同名 `.meta` sidecar 中，不修改 HTML 文件。HTML 被覆盖后，旧批注仍会保留。如果原引文已经不存在，该批注不会显示高亮。SVG、MathML 里的文字和导航区（`nav` / `aside`）不参与批注匹配，避免高亮破坏图形、公式和目录的渲染。

浏览器登录后可以删除 HTML，但没有上传入口；agent 可以上传 HTML、删除批注，但不能新增批注。

## 配置与文件规则

服务端和客户端只维护一个密码变量 `HTML_DROP_PASSWORD`，不需要额外的凭据配置。Compose 从 `.env` 读取密码并注入容器，客户端从自己的环境变量读取同一个值。

`.env` 中的主要配置：

| 变量 | 说明 |
| --- | --- |
| `HTML_DROP_PASSWORD` | 必填，服务端与客户端共用的管理密码；不写入 `config.toml`，不打印到启动日志 |
| `PUBLIC_BASE_URL` | 生产必填，公开访问的纯 origin，不带 `/files` |
| `ALLOW_INSECURE_ANNOTATIONS` | demo 设为 `1`；生产保持 `0` |
| `ANNO_SESSION_MAX_AGE` | 批注 session 有效秒数；生产默认 `1800` |

文件规则：

- 文件名匹配 `^[A-Za-z0-9._-]+\.html$`，大小写不敏感，最多 200 字符。
- 单文件默认上限 50 MB，由 `config.max_file_size` 控制。
- `html-drop-client push` 同名默认覆盖；`--no-clobber` 返回 409。
- 公开 URL 为 `<PUBLIC_BASE_URL>/files/<NAME>`。

## 数据与运维

| 数据 | 容器路径 | 宿主路径 |
| --- | --- | --- |
| HTML 与批注 | `/data/docroot` | `./data/docroot` |
| 配置 | `/data/config` | `./data/config` |

备份或迁移时复制 `./data/`、`docker-compose.yaml` 和 `.env`。密码不在 `./data/` 中，需要单独保存。

修改密码：

```bash
# 修改服务端 .env 后重建容器
docker compose up -d --force-recreate
```

`docker compose restart` 只重启进程，不会重新读取 `.env`，密码保持不变。

修改后旧密码和已有批注 cookie 同时失效。客户端需要把 `HTML_DROP_PASSWORD` 更新为同一个新值。

退出登录会清除当前浏览器的 session cookie。session 是服务端无状态签名 token，已经复制到其他位置的 cookie 在有效期内仍然可用；修改密码会让所有已有 session 立即失效。

以下 daemon 命令通过容器执行：

```bash
docker compose exec html-drop-server html-drop-server <command>
```

| 命令 | 用途 |
| --- | --- |
| `status` | 查看配置、密码状态和 docroot 状态 |
| `config show` | 输出配置 |
| `config path` | 输出配置文件路径 |
| `nginx-config` | 输出 nginx 反向代理片段 |

密码只来自 `HTML_DROP_PASSWORD`，没有查看或轮换命令。`docker compose exec` 不经过镜像 ENTRYPOINT，因此 service 名和命令名各写一次。

常用运维命令：

```bash
docker compose ps
docker compose logs -f --tail 50
docker compose restart
docker compose down
```

## 局限性

- 不修改、不 reload nginx，也不管理证书。
- 只有单份管理密码，不支持 mTLS 或 OAuth。
- 登录没有限流和失败锁定，密码强度是唯一防线。
- 只有一个 docroot，不支持多租户。
- 不保存元数据库；标题从 HTML 读取，mtime 和大小来自 `stat`。
- 管理页只能按文件名即时过滤，不搜索标题或正文。

## 开发与发布

运行测试：

```bash
pytest
bash scripts/docker-smoke.sh   # 需要 docker
```

发布新版本：

```bash
git tag vX.Y.Z
git push origin vX.Y.Z
```

CI 先运行全量 pytest 和 pre-publish container smoke。通过后构建并推送多架构镜像，最后对已发布 tag 执行 post-publish smoke。Git tag `vX.Y.Z` 对应镜像 tag `X.Y.Z`、`X.Y` 和 `sha-<short>`；tag 位于默认分支时还会生成 `latest`。

post-publish smoke 失败时，已推送镜像不会自动删除。处理方式是删除错误 tag，或发布新的 patch 版本。

发布流水线见 `.github/workflows/release-image.yml`。