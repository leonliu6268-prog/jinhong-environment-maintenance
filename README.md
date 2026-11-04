# 金红环境采集连接管理维护

这是独立的维护补丁仓库，不包含生产数据库、连接凭据或完整现场源码。
原后端保留原有 Coding 远程和未提交修改；本仓库不改写其历史。

## 修复内容

- 环境 TCP 连接连续 300 秒未收到数据时关闭并释放资源。
- 总连接默认最多 128 条，同来源最多 32 条；超额新连接被拒绝，健康连接保留。
- 对端半关闭、异常断开后取消定时器并释放名额；启用 TCP keepalive。
- LED 转发使用非阻塞队列轮询、发送超时与重连前清理，防止旧连接滞留。
- 修正风速/风向异常检查参数对调、水位异常检查配置键错误。
- 修正异常记录查询错误及缺少结束字段时的重复告警问题；按测点隔离异常记录。
- 修正 LED 温度、湿度、噪声原始寄存器重复乘 10 的问题。
- 不调整传感器解码、实时数据保存、报警阈值和省厅上传策略。

参数可通过 `ENV_TCP_IDLE_TIMEOUT_SEC`、`ENV_TCP_MAX_CONNECTIONS`、
`ENV_TCP_MAX_PER_PEER` 配置。总连接上限允许 1 至 256，同来源上限不得超过总上限。

## 验证

```sh
python -B -m unittest discover -s tests -v
python -B tools/validate_staged.py ORIGINAL_SOURCE STAGED_SOURCE
```

补充字段修复由 `tools/prepare_field_fixes.py` 在已部署的连接补丁基线上生成。
完整 14 项测试需设置 `ENV_FIX_BASE_SOURCE` 为该私有基线文件路径；未提供时
只执行独立连接和 LED 清理测试，字段集成测试明确标记跳过。

`tools/prepare_patch.py ORIGINAL_SOURCE STAGED_SOURCE` 仅生成新的待部署副本，
拒绝覆盖原文件，并核对现场基线 SHA-256，避免覆盖后续修改。
`validate_staged.py` 通过 AST 比较确认原采集和保存函数未被修改。

本地 Python 3.14 与现场 Python 3.10.1 的 14 项隔离测试均已通过。
隔离测试使用本机随机端口、模拟数据库与 LED，未连接传感器或写生产数据库。
用户明确确认后已备份并部署，两次重载仅针对环境采集服务。
生产复查确认环境与水位样本更新、FTP 接收并回读一致、连接资源回落。
环境站的多项原始测值仍为 0，设备/传感器问题尚未排除，不声称测量全部恢复。

`tools/audit_environment_health.py` 为只读审计工具；
`tools/verify_environment_delivery.py` 会通过原上传器发送一份真实实时文件和状态文件，
不会改写值或采样时间。两者须使用现场原 backend 工作目录及运行环境。
生产验证记录见 [docs/verification-2026-11-04.md](docs/verification-2026-11-04.md)。

部署步骤见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。
