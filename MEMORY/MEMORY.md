# MEMORY/

跨会话"为什么 + 边界规则"的纯索引（L2 SSOT）；新条目追加到本文件末尾即可。
记忆跟 repo 走——只活这一份，不写 agent 私有 memory（如 `~/.claude/...`）。

- [流式上传按 Content-Length 限读](streaming-upload-content-length.md) — HTML 字节走 `PUT /files/<name>` 原始 body，不进工具参数；HTTP/1.1 socket read 不会在 body 结束时 EOF，服务端按 Content-Length 限读、客户端显式发 Content-Length（不支持 chunked）。
