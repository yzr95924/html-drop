---
name: streaming-upload-content-length
description: HTML 字节走 PUT /files/<name> 原始 HTTP body，不进工具参数；HTTP/1.1 socket read 不会在 body 结束时返回 EOF，服务端必须按 Content-Length 限读，客户端必须显式发 Content-Length（不支持 chunked）
metadata:
  type: project
---

# 流式上传：原始 body + 按 Content-Length 限读

- HTML 字节走 `PUT /files/<name>` 的原始 HTTP body，不经过 agent 工具参数（大文件不进 LLM context）。
- 服务端读 body 一律按 `Content-Length` 显式限长，绝不读直到 EOF。
- 客户端发 PUT 必须显式设置 `Content-Length`；chunked transfer 不支持，缺失直接 411。

## 为什么

HTTP/1.1 socket 的 `read(N)` 不会在 body 结束时返回 0。stdlib `socket.makefile('rb', 0)`
（`BaseHTTPRequestHandler` 的 `rbufsize=0`）返回无缓冲 `SocketIO`；`SocketIO.readinto` 调
`recv_into`，只在**对端关闭**时返回 0（EOF）。HTTP/1.1 keep-alive 下，客户端送完 body 后不会
关连接（它在等响应），下一次 `read(N)` 会阻塞等更多字节，直到客户端超时（5s+）才关；server
这时才解阻塞，但客户端早已放弃，结果是 `BrokenPipeError`。

`storage.upload_stream` 因此接收 `content_length`，按
`min(chunk_size, content_length - bytes_written)` 限读，读到声明长度即停。

## 适用边界

- 任何新增的流式 body 路由（`streams_body=True`）都必须按 Content-Length 限读。
- 除非明确实现 chunked transfer encoding（当前不支持）。