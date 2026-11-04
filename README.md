# 金红环境采集连接管理维护

这是独立的维护补丁仓库，不包含生产数据库、连接凭据或完整现场源码。
原后端保留原有 Coding 远程和未提交修改；本仓库不改写其历史。

## 修复内容

- 环境 TCP 连接连续 300 秒未收到数据时关闭并释放资源。
- 总连接默认最多 128 条，同来源最多 32 条；超额新连接被拒绝，健康连接保留。
- 对端半关闭、异常断开后取消定时器并释放名额；启用 TCP keepalive。
- LED 转发使用非阻塞队列轮询、发送超时与重连前清理，防止旧连接滞留。
- 不调整传感器解码、数据库保存、报警阈值和省厅上传策略。

参数可通过 `ENV_TCP_IDLE_TIMEOUT_SEC`、`ENV_TCP_MAX_CONNECTIONS`、
`ENV_TCP_MAX_PER_PEER` 配置。总连接上限允许 1 至 256，同来源上限不得超过总上限。

## 验证

```sh
python -B -m unittest discover -s tests -v
python -B tools/validate_staged.py ORIGINAL_SOURCE STAGED_SOURCE
```

`tools/prepare_patch.py ORIGINAL_SOURCE STAGED_SOURCE` 仅生成新的待部署副本，
拒绝覆盖原文件，并核对现场基线 SHA-256，避免覆盖后续修改。
`validate_staged.py` 通过 AST 比较确认原采集和保存函数未被修改。

本地 Python 3.14 与现场 Python 3.10.1 隔离测试均已通过。
隔离测试使用本机随机端口和模拟 LED，未连接传感器或写生产数据库。
截至本次提交，生产程序尚未替换或重载；不声称硬件端已恢复。

部署步骤见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。
