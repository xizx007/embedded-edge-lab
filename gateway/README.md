# 家居网关 · 丢失一次 ACK 会怎样

这份主机实验复现 i.MX6ULL 网关与 PC 之间的告警补传。发送端模拟人体感应和开窗事件，接收端在第一条记录入库后立刻断开 TCP。两边都使用 SQLite，网关重启后重新打开同一数据库。

```sh
python gateway/demo.py
python -m unittest discover -s gateway -v
```

运行时可看到第一条事件出现两次，最终只有两行数据。

```text
PC seq=1  motion  stored
PC disconnects before sending the first ACK
Gateway goes offline with two pending events
PC seq=1  motion  duplicate
PC seq=2  window_open  stored
Recovered: 2 ACKs, 2 unique events, 0 pending
```

[协议实现](protocol.py)使用 4 字节大端长度和 UTF-8 JSON，正文上限 4096 字节。每台网关使用自己的持久化数据库，一次只发一条。PC 提交事务后返回设备名和序号。收到重复事件仍回复确认，同键不同内容则拒绝。网关只在确认匹配时删除本地记录。

## Qt 接收端

安装 PyQt5 后在两个终端分别运行下面两行。第一行打开窗口，第二行产生两条事件。也可以运行 `python gateway/monitor.py --check` 进行无窗口回环测试。

```sh
python gateway/monitor.py
python gateway/demo.py --qt
```

Qt 窗口只显示本次连接后新入库的事件。演示数据库位于工作目录，保留 `gateway.db` 以维持序号连续。若重置网关数据库，应同时更换设备标识或引入会话编号，避免与历史序号冲突。

当前为 Python / Qt 的本机验证版本，仅监听 127.0.0.1。没有接入 Linux 字符设备、实际舵机和传感器，也没有实现公网认证与加密。
