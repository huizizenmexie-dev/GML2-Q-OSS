# GrokBot 自有模型接入

`gmlq.observe` 每次把当前请求交给一个明确选择的适配器。两个角色分别为 `observe` 和 `mine`。角色名只表示任务，无法证明服务商或实际模型身份。此接口与 `gmlq.research` 的编号邮箱独立，勿混用目录。

```python
from gmlq.observe.peer import make_peer

peer = make_peer("mailbox", mailbox="mailboxes/trial-01", timeout=300)
# 在研究循环中调用，request 由控制器生成
# response = peer(role, request)
```

两种方式都只接收单个 UTF-8 JSON 对象，拒绝重复键、非有限数字、代码围栏、数组和附加解释。响应文件或整个 HTTP 响应体最多 1 MiB。返回值还须由研究循环校验业务字段。适配器不会执行返回的代码，也不会在失败时替换成示例结果。

## 文件交接

1. 每项独立试验使用新的私有目录。给外部程序开放所需角色的子目录，隔离运行记录、其他角色和后续数据。目录名本身没有权限隔离效果。
2. 角色程序扫描对应子目录中尚无配对回复的 `*.request.json`。每次同步调用发布一个请求并等待，单个研究循环按顺序调用。一个目录只运行一个控制器，每个角色只指定一个回复程序。
3. 按 `request.instruction` 和当次数据生成对象。把完整回复先写入同目录的唯一临时文件，关闭后原子发布到 `<request_id>.response.json`。保留原请求和已有回复。不要将任何密钥写入文件。
4. 超时后请求仍保留。重启控制器，使用同一目录、同一角色和相同请求即可读取已完成的回复。重新采样、改变模型或开启独立试验时请换目录，避免复用旧答案。

文件布局如下。尖括号内容由实际值替换。

```text
<mailbox>/<role>/<request_id>.request.json
<mailbox>/<role>/<request_id>.response.json
```

下面两条只示意外层格式。真实请求和回复的内部字段遵循当次指令。

```json
{"request_id":"<同一编号>","role":"observe","request":{"instruction":"<当次指令>"}}
```

```json
{"request_id":"<同一编号>","response":{}}
```

编号由 `gmlq._common.digest({"role": role, "request": request})` 计算。它对键排序、紧凑分隔、保留 Unicode 的 UTF-8 JSON 求 SHA-256，用小写十六进制表示。回复程序直接复制编号即可。改变对象键顺序不影响编号，数组顺序会影响编号。控制器通过同目录临时文件和硬链接原子发布，要求文件系统支持硬链接。已有请求必须与原始字节完全一致。禁止把请求、回复或角色目录换成符号链接。编号仅校验配对关系，无法验证回复者身份。

## 直接调用兼容服务

仅当管理员已确认服务可接收当次研究数据时，使用 `make_peer("chat", timeout=300)`。控制器会将本次指令和数据发往配置的服务。配置来自启动进程的环境变量。

| 环境变量 | 要求 |
| --- | --- |
| `GML_CHAT_URL` | 完整端点，路径以 `/chat/completions` 结尾。远程使用 HTTPS，仅回环地址或 localhost 可使用 HTTP。禁止内嵌账户、查询串和片段。 |
| `GML_MODEL` | 服务接受的非空模型名称。 |
| `GML_CHAT_KEY` | 从私有环境注入，仅用于 Bearer 认证。回环服务可以省略。 |

例如，本地兼容服务可能使用 `http://127.0.0.1:8000/v1/chat/completions`。适配器不会启动服务。无需将密钥写入命令行参数、配置文件、请求数据或源码。

每次调用独立发送一次 POST。系统消息包含角色、控制器的 `instruction` 和单对象输出要求。用户消息包含剩余字段组成的 JSON。适配器不附加历史对话。服务须返回一个选项，其 `choices[0].message.content` 是包含 JSON 对象的字符串。不会跟随重定向、使用环境代理或自动重试。HTTP 超时按套接字操作计算，文件超时按单次等待计算，单位均为秒。HTTP 模式没有邮箱缓存，失败后重跑可能产生额外调用。

## 本地自检

```sh
python -m unittest tests.test_observe_peer -v
```

测试只使用临时目录和本机回环模拟服务。通过测试能确认传输、恢复和错误处理逻辑，实际模型兼容性仍需在部署环境核对。
