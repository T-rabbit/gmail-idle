# Gmail IMAP IDLE 实时推送

通过 IMAP IDLE 长连接监听 Gmail 新邮件，实时推送到 Telegram。

## 功能特性

- 📧 **实时推送** — 通过 IMAP IDLE 长连接监听新邮件
- 🔔 **Telegram 通知** — 新邮件秒级推送到 Telegram
- 🔑 **验证码识别** — 自动识别并高亮显示验证码
- 🔄 **轮询兜底** — 每 60 秒轮询检查，防止 IDLE 推送失败
- 📊 **日志记录** — 详细记录运行状态和错误信息

## 配置说明

### 环境变量

编辑 `gmail_idle.py` 中的配置部分：

```python
# Gmail IMAP 配置
IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
EMAIL = "your-email@gmail.com"
PASSWORD = "your-app-password"  # Gmail 应用专用密码

# Telegram 配置
TG_BOT_TOKEN = "your-bot-token"
TG_CHAT_ID = "your-chat-id"

# 推送配置
CHECK_INTERVAL = 300  # IDLE 超时时间（秒）
POLL_INTERVAL = 60   # 轮询兜底间隔（秒）

# 代理配置（可选）
PROXY = "http://192.168.8.100:7890"
```

### 获取 Gmail 应用专用密码

1. 访问 [Google 账号安全设置](https://myaccount.google.com/security)
2. 启用两步验证
3. 生成应用专用密码

### 获取 Telegram Bot Token

1. 在 Telegram 中找到 @BotFather
2. 发送 `/newbot` 创建新 Bot
3. 获取 Bot Token

## 使用方法

### 安装依赖

```bash
pip install imapclient requests
```

### 启动服务

```bash
python3 gmail_idle.py
```

### 后台运行

```bash
nohup python3 gmail_idle.py > /dev/null 2>&1 &
```

## 文件说明

- `gmail_idle.py` — 主程序文件
- `~/.local/share/gmail-idle/seen.json` — 已知邮件记录
- `~/.local/share/gmail-idle/idle.log` — 运行日志

## 注意事项

1. **网络稳定性** — IMAP IDLE 需要稳定的网络连接
2. **Gmail 限制** — Gmail 可能会限制频繁的 IMAP 连接
3. **代理配置** — 如果需要代理，确保代理服务稳定

## 故障排除

### 常见问题

1. **连接失败** — 检查网络和代理配置
2. **认证失败** — 确认 Gmail 应用专用密码正确
3. **推送延迟** — Gmail IMAP IDLE 本身存在延迟，考虑使用 Gmail Push Notifications API

## License

MIT
