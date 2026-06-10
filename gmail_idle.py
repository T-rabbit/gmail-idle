#!/usr/bin/env python3
"""
Gmail IMAP IDLE 实时推送
- 通过 IMAP IDLE 长连接监听新邮件
- 有新邮件秒级推送到 Telegram
- 自动识别验证码并高亮显示
"""

import imaplib
import imapclient
import email
import time
import json
import os
import signal
import sys
import html as html_mod
import socket
import re
import requests
from email.header import decode_header
from datetime import datetime

# ========== 配置 ==========
IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
EMAIL = "yaochaojie5@gmail.com"
PASSWORD = "etkebjecwtskqxwn"

TG_BOT_TOKEN = "8692254415:AAGrDreacc7LmqA5AvyKWMkNEXf2nJFOAig"
TG_CHAT_ID = "893290796"

CHECK_INTERVAL = 300
POLL_INTERVAL = 60  # 轮询兜底间隔（秒）
PROXY = "http://192.168.8.100:7890"
SEEN_FILE = os.path.expanduser("~/.local/share/gmail-idle/seen.json")
LOG_FILE = os.path.expanduser("~/.local/share/gmail-idle/idle.log")

# ========== 工具函数 ==========
def ensure_dirs():
    os.makedirs(os.path.dirname(SEEN_FILE), exist_ok=True)
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

def log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    with open(LOG_FILE, "a") as f:
        f.write(line + "\n")

def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r") as f:
            return set(json.load(f))
    return set()

def save_seen(seen):
    with open(SEEN_FILE, "w") as f:
        json.dump(list(seen), f)

def decode_str(s):
    if s is None:
        return ""
    parts = decode_header(s)
    result = []
    for part, charset in parts:
        if isinstance(part, bytes):
            result.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            result.append(part)
    return "".join(result)

def extract_text_from_html(html_content):
    """从 HTML 中提取纯文本"""
    # 移除 style 和 script 标签
    text = re.sub(r'<style[^>]*>.*?</style>', '', html_content, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'<script[^>]*>.*?</script>', '', text, flags=re.DOTALL | re.IGNORECASE)
    # 将 br/p/div 转换为换行
    text = re.sub(r'<br\s*/?>|</p>|</div>|</tr>|</li>', '\n', text, flags=re.IGNORECASE)
    # 移除所有其他 HTML 标签
    text = re.sub(r'<[^>]+>', '', text)
    # HTML 实体解码
    text = html_mod.unescape(text)
    # 清理多余空白
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n\s*\n', '\n', text)
    return text.strip()

def extract_verification_code(subject, body_text):
    """
    智能提取验证码（支持纯数字和字母数字混合）
    返回: (code, code_type) 或 (None, None)
    """
    combined = subject + " " + body_text
    
    # 模式1: 主题中直接包含验证码 (如 "验证码: 5125" 或 "验证码 | AkileCloud")
    m = re.search(r'(?:验证码|验证[码碼]|校验码|确认码|auth(?:entication)?\s*code|otp|verification\s*code)[\s:：]*(\d{3,8})', combined, re.IGNORECASE)
    if m:
        return m.group(1), "验证码"
    
    # 模式2: "您的验证码是 XXXX" / "Your code is XXXX" (支持字母数字混合)
    m = re.search(r'(?:您的|你的|the|your)?\s*(?:验证码|校验码|确认码|code|otp)[\s:：]*(?:是|为|is|:)?\s*[:：]?\s*([A-Za-z0-9]{3,10})', combined, re.IGNORECASE)
    if m:
        code = m.group(1)
        # 排除常见非验证码的词
        if code.lower() not in ('the', 'and', 'for', 'you', 'this', 'that', 'with', 'from'):
            return code, "验证码"
    
    # 模式3: 正则匹配 "验证码是：XXXX" 附近的字母数字
    m = re.search(r'验证码[是为：:\s]*([A-Za-z0-9]{3,10})', combined, re.IGNORECASE)
    if m:
        return m.group(1), "验证码"
    
    # 模式4: 邮件主题暗示是验证码邮件，提取独立的4-8位字母数字
    if re.search(r'(?:验证|code|otp|sign|login|登录|注册|register)', subject, re.IGNORECASE):
        # 先找字母数字混合的
        codes = re.findall(r'(?<![A-Za-z0-9])([A-Za-z0-9]{4,10})(?![A-Za-z0-9])', body_text)
        # 过滤掉常见非验证码词
        stopwords = {'http', 'https', 'html', 'style', 'class', 'div', 'span', 'table', 'width', 'height', 'color', 'font', 'text', 'align', 'margin', 'padding', 'border', 'background'}
        for code in codes:
            if code.lower() not in stopwords and not code.isdigit():
                return code, "验证码"
        # 再找纯数字的
        codes = re.findall(r'(?<!\d)(\d{4,8})(?!\d)', body_text)
        for code in codes:
            if int(code) > 100:  # 排除太小的数字
                return code, "验证码"
    
    # 模式5: 纯数字4-8位，出现在邮件正文开头或显眼位置
    lines = body_text.split('\n')
    for line in lines[:10]:
        line = line.strip()
        m = re.match(r'^(\d{4,8})$', line)
        if m:
            return m.group(1), "验证码"
    
    return None, None

def get_email_body(msg):
    """提取邮件正文（纯文本，支持 HTML 邮件）"""
    body = ""
    
    if msg.is_multipart():
        # 优先取 text/plain
        for part in msg.walk():
            ct = part.get_content_type()
            cd = str(part.get("Content-Disposition", ""))
            if ct == "text/plain" and "attachment" not in cd:
                payload = part.get_payload(decode=True)
                charset = part.get_content_charset() or "utf-8"
                body = payload.decode(charset, errors="replace")
                break
        # 如果没有 text/plain，取 text/html
        if not body:
            for part in msg.walk():
                ct = part.get_content_type()
                cd = str(part.get("Content-Disposition", ""))
                if ct == "text/html" and "attachment" not in cd:
                    payload = part.get_payload(decode=True)
                    charset = part.get_content_charset() or "utf-8"
                    html_content = payload.decode(charset, errors="replace")
                    body = extract_text_from_html(html_content)
                    break
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            ct = msg.get_content_type()
            charset = msg.get_content_charset() or "utf-8"
            raw = payload.decode(charset, errors="replace")
            if ct == "text/html":
                body = extract_text_from_html(raw)
            else:
                body = raw
    
    return body[:500] if body else ""

def send_telegram(text):
    """发送 Telegram 消息（通过代理）"""
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TG_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    proxies = {"http": PROXY, "https": PROXY} if PROXY else None
    try:
        resp = requests.post(url, json=payload, timeout=10, proxies=proxies)
        if resp.status_code == 200:
            log("✅ Telegram 推送成功")
        else:
            log(f"❌ Telegram 推送失败: {resp.status_code} {resp.text[:200]}")
    except Exception as e:
        log(f"❌ Telegram 推送异常: {e}")

def format_notification(subject, sender, date_str, snippet, code=None, code_type=None):
    """格式化邮件通知"""
    # 转义 HTML 特殊字符
    sender = html_mod.escape(sender)
    subject = html_mod.escape(subject)
    date_str = html_mod.escape(date_str)
    
    text = f"📧 <b>新邮件</b>\n\n"
    text += f"👤 <b>发件人:</b> {sender}\n"
    text += f"📝 <b>主题:</b> {subject}\n"
    text += f"🕐 <b>时间:</b> {date_str}\n"
    
    # 如果检测到验证码，突出显示（用代码块）
    if code:
        text += f"\n🔑 <b>{html_mod.escape(code_type)}:</b>\n"
        text += f"<pre>{html_mod.escape(code)}</pre>\n"
    
    if snippet:
        # 截断预览
        preview = snippet[:300]
        if len(snippet) > 300:
            preview += "..."
        text += f"\n💬 <b>预览:</b>\n{html_mod.escape(preview)}"
    
    return text

def fetch_new_emails(client, seen, extra_uids=None):
    """获取并推送新邮件"""
    new_count = 0
    try:
        client.select_folder("INBOX", readonly=True)
        
        # 搜索所有邮件，与 seen 集合对比找出新邮件
        all_ids = set(client.search(["ALL"]))
        search_ids = all_ids
        if extra_uids:
            search_ids.update(extra_uids)
        
        for msg_id in search_ids:
            if msg_id in seen:
                continue
            
            try:
                # 获取邮件头
                response = client.fetch([msg_id], ["RFC822.HEADER"])
                raw_header = response[msg_id][b"RFC822.HEADER"]
                msg = email.message_from_bytes(raw_header)
                
                subject = decode_str(msg.get("Subject", ""))
                sender = decode_str(msg.get("From", ""))
                date_str = msg.get("Date", "")
                
                # 获取完整邮件（包含正文）
                response_body = client.fetch([msg_id], ["RFC822"])
                raw_body = response_body[msg_id][b"RFC822"]
                full_msg = email.message_from_bytes(raw_body)
                
                # 提取正文
                snippet = get_email_body(full_msg)
                
                # 智能提取验证码
                code, code_type = extract_verification_code(subject, snippet)
                
                # 发送通知
                notification = format_notification(subject, sender, date_str, snippet, code, code_type)
                send_telegram(notification)
                
                seen.add(msg_id)
                new_count += 1
                time.sleep(1)  # 避免 Telegram API 限流
                
            except Exception as e:
                log(f"⚠️ 处理邮件 {msg_id} 失败: {e}")
                
    except Exception as e:
        log(f"❌ 搜索邮件失败: {e}")
    
    return new_count

def main():
    ensure_dirs()
    log("🚀 Gmail IMAP IDLE 推送服务启动")
    
    seen = load_seen()
    log(f"📋 已知邮件数: {len(seen)}")
    
    # 发送启动通知
    send_telegram("🟢 <b>Gmail 推送服务已启动</b>\n\n监听中，有新邮件会即时推送~")
    
    while True:
        client = None
        try:
            # 建立 IMAP 连接（设置超时）
            log("🔌 连接 Gmail IMAP...")
            socket.setdefaulttimeout(30)
            client = imapclient.IMAPClient(IMAP_HOST, port=IMAP_PORT, ssl=True, timeout=30)
            client.login(EMAIL, PASSWORD)
            log("✅ IMAP 登录成功")
            
            # 选择收件箱
            client.select_folder("INBOX", readonly=True)
            
            # 启动时标记所有现有邮件为已知（避免推送旧邮件）
            all_existing = client.search(["ALL"])
            for msg_id in all_existing:
                seen.add(msg_id)
            save_seen(seen)
            log(f"📋 已标记 {len(all_existing)} 封现有邮件为已知")
            
            # 进入 IDLE 模式
            log("⏳ 进入 IDLE 模式，等待新邮件...")
            client.idle()
            
            # 等待 IDLE 通知或超时
            start_time = time.time()
            last_poll = start_time
            while time.time() - start_time < CHECK_INTERVAL:
                try:
                    responses = client.idle_check(timeout=30)
                    
                    if responses:
                        log(f"📬 收到 IMAP 响应: {responses}")
                        client.idle_done()
                        
                        # 从 IDLE 响应中提取新 UID
                        new_uids = set()
                        has_new = False
                        for resp in responses:
                            if len(resp) >= 2:
                                if resp[1] == b'EXISTS':
                                    has_new = True
                                elif resp[1] == b'FETCH':
                                    for i, item in enumerate(resp[2]):
                                        if item == b'UID' and i + 1 < len(resp[2]):
                                            uid = resp[2][i + 1]
                                            if uid not in seen:
                                                new_uids.add(uid)
                        
                        if has_new or new_uids:
                            new_count = fetch_new_emails(client, seen, extra_uids=new_uids)
                            save_seen(seen)
                            
                            if new_count > 0:
                                log(f"📨 推送了 {new_count} 封新邮件")
                        
                        log("⏳ 重新进入 IDLE 模式...")
                        client.idle()
                        last_poll = time.time()
                    
                    # 兜底轮询：即使 IDLE 没有通知，也定期检查
                    elif time.time() - last_poll >= POLL_INTERVAL:
                        log("🔄 定时轮询检查新邮件...")
                        try:
                            client.idle_done()
                        except:
                            pass
                        
                        # 重置 socket 超时以进行搜索
                        socket.setdefaulttimeout(60)
                        
                        new_count = fetch_new_emails(client, seen)
                        save_seen(seen)
                        
                        if new_count > 0:
                            log(f"📨 轮询推送了 {new_count} 封新邮件")
                        
                        last_poll = time.time()
                        
                        # 重置 socket 超时并重新进入 IDLE
                        socket.setdefaulttimeout(30)
                        log("⏳ 重新进入 IDLE 模式...")
                        client.idle()
                        
                except imapclient.exceptions.IMAPClientError as e:
                    log(f"⚠️ IDLE 检查异常: {e}")
                    break
                except Exception as e:
                    log(f"⚠️ IDLE 等待异常: {e}")
                    break
            
            try:
                client.idle_done()
            except:
                pass
            
            log(f"🔄 IDLE 超时 ({CHECK_INTERVAL}s)，重新连接...")
            
        except imapclient.exceptions.IMAPClientError as e:
            log(f"❌ IMAP 错误: {e}")
        except Exception as e:
            log(f"❌ 连接异常: {e}")
        finally:
            if client:
                try:
                    client.logout()
                except:
                    pass
        
        log(f"⏳ 10 秒后重连...")
        time.sleep(10)

if __name__ == "__main__":
    def signal_handler(sig, frame):
        log("🛑 收到停止信号，正在退出...")
        send_telegram("🔴 <b>Gmail 推送服务已停止</b>")
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    main()
