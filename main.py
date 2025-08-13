
import os, json, random, sqlite3, time
from typing import Optional, Tuple
from dotenv import load_dotenv

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, CallbackQueryHandler, MessageHandler, filters

# ===== ENV =====
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x]
WEBSITE_URL = os.getenv("WEBSITE_URL", "https://bio.site/Cashflowgirl").strip()
COOLDOWN_SECONDS = int(os.getenv("COOLDOWN_SECONDS", "30"))
DEFAULT_REWARD = int(os.getenv("REWARD_PER_AD", "5"))

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN missing. Set it in .env or environment.")

DB_PATH = os.getenv("DB_PATH", "db.sqlite3")
ADS_PATH = os.getenv("ADS_PATH", "ads.json")

# ===== DB =====
def db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    con = db(); cur = con.cursor()
    cur.execute('''
        CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            balance INTEGER DEFAULT 0,
            ads_watched INTEGER DEFAULT 0,
            last_claim_ts INTEGER DEFAULT 0
        )
    ''')
    cur.execute('''
        CREATE TABLE IF NOT EXISTS ad_claims(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            ad_id TEXT,
            claimed_at INTEGER,
            UNIQUE(user_id, ad_id)
        )
    ''')
    cur.execute('''
        CREATE TABLE IF NOT EXISTS withdrawals(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            amount INTEGER,
            status TEXT,
            requested_at INTEGER,
            reviewed_at INTEGER DEFAULT 0,
            note TEXT
        )
    ''')
    con.commit(); con.close()

def get_or_create_user(user_id: int, username: Optional[str]):
    con = db(); cur = con.cursor()
    cur.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    if row is None:
        cur.execute("INSERT INTO users(user_id, username) VALUES(?,?)", (user_id, username or ""))
        con.commit(); cur.execute("SELECT * FROM users WHERE user_id=?", (user_id,)); row = cur.fetchone()
    con.close(); return row

def get_user(user_id: int):
    con = db(); cur = con.cursor()
    cur.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
    row = cur.fetchone(); con.close(); return row

def update_user_balance(user_id: int, delta: int):
    con = db(); cur = con.cursor()
    cur.execute("UPDATE users SET balance=balance+?, ads_watched=ads_watched+(CASE WHEN ?>0 THEN 1 ELSE 0 END) WHERE user_id=?", (delta, delta, user_id))
    con.commit(); con.close()

def set_last_claim(user_id: int, ts: int):
    con = db(); cur = con.cursor()
    cur.execute("UPDATE users SET last_claim_ts=? WHERE user_id=?", (ts, user_id))
    con.commit(); con.close()

def record_ad_claim(user_id: int, ad_id: str) -> bool:
    con = db(); cur = con.cursor()
    try:
        cur.execute("INSERT INTO ad_claims(user_id, ad_id, claimed_at) VALUES(?,?,?)", (user_id, ad_id, int(time.time())))
        con.commit(); ok=True
    except sqlite3.IntegrityError:
        ok=False
    con.close(); return ok

def list_pending_withdrawals(limit: int = 30):
    con = db(); cur = con.cursor()
    cur.execute("SELECT * FROM withdrawals WHERE status='pending' ORDER BY requested_at ASC LIMIT ?", (limit,))
    rows = cur.fetchall(); con.close(); return rows

def create_withdrawal(user_id: int, amount: int) -> Tuple[bool, str, Optional[int]]:
    con = db(); cur = con.cursor()
    cur.execute("SELECT balance FROM users WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    if row is None: con.close(); return False, "User not found.", None
    if amount <= 0: con.close(); return False, "Amount must be positive.", None
    if row["balance"] < amount: con.close(); return False, "Insufficient balance.", None
    cur.execute("UPDATE users SET balance=balance-? WHERE user_id=?", (amount, user_id))
    cur.execute("INSERT INTO withdrawals(user_id, amount, status, requested_at) VALUES(?, ?, 'pending', ?)", (user_id, amount, int(time.time())))
    wid = cur.lastrowid; con.commit(); con.close()
    return True, f"Withdrawal request #{wid} submitted for {amount}.", wid

def set_withdraw_status(withdraw_id: int, status: str, note: str=""):
    con = db(); cur = con.cursor()
    cur.execute("SELECT * FROM withdrawals WHERE id=?", (withdraw_id,))
    w = cur.fetchone()
    if not w: con.close(); return False, "Withdrawal not found."
    if w["status"] != "pending": con.close(); return False, f"Already {w['status']}."
    cur.execute("UPDATE withdrawals SET status=?, reviewed_at=?, note=? WHERE id=?", (status, int(time.time()), note, withdraw_id))
    con.commit(); con.close(); return True, f"Withdrawal #{withdraw_id} marked as {status}."

def refund_withdrawal(withdraw_id: int):
    con = db(); cur = con.cursor()
    cur.execute("SELECT * FROM withdrawals WHERE id=?", (withdraw_id,)); w = cur.fetchone()
    if not w: con.close(); return False, "Withdrawal not found."
    if w["status"] != "pending": con.close(); return False, "Can only refund pending withdrawals."
    cur.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (w["amount"], w["user_id"]))
    con.commit(); con.close(); return True, f"Refunded {w['amount']} to user {w['user_id']} for withdrawal #{withdraw_id}."

# ===== ADS =====
def load_ads():
    if not os.path.exists(ADS_PATH): return []
    try:
        with open(ADS_PATH, "r", encoding="utf-8") as f: return json.load(f)
    except Exception: return []

def pick_random_ad():
    ads = load_ads()
    return random.choice(ads) if ads else None

# ===== UI =====
def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🎥 Watch Ad", callback_data="watch_ad")],
        [InlineKeyboardButton("💰 Balance", callback_data="balance"), InlineKeyboardButton("🧾 Withdraw", callback_data="withdraw")],
        [InlineKeyboardButton("🌐 Website", url=WEBSITE_URL)]
    ])

# ===== Handlers =====
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    get_or_create_user(u.id, u.username)
    msg = "👋 Welcome! Watch ads and earn.\nEach ad can be claimed once. Cooldown applies."
    if update.message:
        await update.message.reply_text(msg, reply_markup=main_menu())
    else:
        await update.callback_query.message.reply_text(msg, reply_markup=main_menu())

async def on_menu_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query; await q.answer()
    if q.data == "watch_ad": await send_ad(update, context)
    elif q.data == "balance": await show_balance(update, context)
    elif q.data == "withdraw": await withdraw_prompt(update, context)

async def send_ad(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user; get_or_create_user(u.id, u.username)
    row = get_user(u.id); now = int(time.time())
    wait = max(0, (row["last_claim_ts"] + int(os.getenv("COOLDOWN_SECONDS","30"))) - now)
    if wait > 0:
        await update.callback_query.message.reply_text(f"⏳ Wait {wait}s before next ad."); return
    ad = pick_random_ad()
    if not ad:
        await update.callback_query.message.reply_text("No ads available yet."); return
    ad_id = ad.get("id", f"ad_{random.randint(1,999999)}")
    reward = int(ad.get("reward", DEFAULT_REWARD))
    context.user_data["current_ad"] = {"id": ad_id, "reward": reward, "type": ad.get("type","text"), "ad": ad}
    claim_btn = InlineKeyboardMarkup([[InlineKeyboardButton(f"✅ Claim +{reward}", callback_data="claim_reward")]])
    t = ad.get("type","text")
    if t == "text":
        await update.callback_query.message.reply_text(ad.get("text","Sponsored"), reply_markup=claim_btn)
    elif t == "image":
        await update.callback_query.message.reply_photo(photo=ad.get("url"), caption=ad.get("caption","Sponsored"), reply_markup=claim_btn)
    elif t == "video":
        await update.callback_query.message.reply_video(video=ad.get("url"), caption=ad.get("caption","Sponsored"), reply_markup=claim_btn)
    else:
        await update.callback_query.message.reply_text("Unsupported ad type.", reply_markup=main_menu())

async def claim_reward(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query; u = update.effective_user; await q.answer()
    info = context.user_data.get("current_ad")
    if not info:
        await q.message.reply_text("No active ad. Tap Watch Ad.", reply_markup=main_menu()); return
    if not record_ad_claim(u.id, info["id"]):
        await q.message.reply_text("❌ Already claimed this ad.", reply_markup=main_menu()); return
    update_user_balance(u.id, info["reward"]); set_last_claim(u.id, int(time.time()))
    await q.message.reply_text(f"✅ Claimed +{info['reward']}!", reply_markup=main_menu())
    context.user_data["current_ad"] = None

async def show_balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = get_user(update.effective_user.id)
    await update.callback_query.message.reply_text(f"💰 Balance: {u['balance']}\n🎬 Ads Watched: {u['ads_watched']}", reply_markup=main_menu())

async def withdraw_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.message.reply_text("Enter: `/withdraw 100`", parse_mode="Markdown", reply_markup=main_menu())

async def withdraw_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user; get_or_create_user(u.id, u.username)
    if not context.args:
        await update.message.reply_text("Usage: `/withdraw <amount>`", parse_mode="Markdown"); return
    try:
        amount = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Amount must be a number."); return
    ok, msg, wid = create_withdrawal(u.id, amount); await update.message.reply_text(msg)
    if ok and ADMIN_IDS:
        for aid in ADMIN_IDS:
            try:
                await context.bot.send_message(aid, f"🧾 Withdraw #{wid}\nUser: {u.id} (@{u.username})\nAmount: {amount}\nUse /approve {wid} or /reject {wid} <reason>")
            except Exception: pass

def is_admin(uid:int)->bool: return uid in ADMIN_IDS

async def pending_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    rows = list_pending_withdrawals()
    if not rows: await update.message.reply_text("No pending withdrawals."); return
    lines = ["Pending:"] + [f"#{r['id']} — user {r['user_id']} — amount {r['amount']} — requested_at {r['requested_at']}" for r in rows]
    await update.message.reply_text("\n".join(lines))

async def approve_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    if not context.args: await update.message.reply_text("Usage: /approve <withdraw_id>"); return
    try: wid = int(context.args[0])
    except ValueError: await update.message.reply_text("withdraw_id must be an integer."); return
    ok, msg = set_withdraw_status(wid, "approved", "Approved by admin"); await update.message.reply_text(msg)

async def reject_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    if not context.args: await update.message.reply_text("Usage: /reject <withdraw_id> <reason>"); return
    try: wid = int(context.args[0])
    except ValueError: await update.message.reply_text("withdraw_id must be an integer."); return
    reason = " ".join(context.args[1:]) if len(context.args)>1 else "No reason"
    ok_refund, _ = refund_withdrawal(wid)
    ok, msg = set_withdraw_status(wid, "rejected", reason)
    if ok: msg += " (User refunded.)" if ok_refund else " (Refund failed or not needed.)"
    await update.message.reply_text(msg)

async def unknown(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Unknown command. Use /start.")

def main():
    init_db()
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(on_menu_click, pattern="^(watch_ad|balance|withdraw)$"))
    app.add_handler(CallbackQueryHandler(claim_reward, pattern="^claim_reward$"))
    app.add_handler(CommandHandler("withdraw", withdraw_cmd))
    app.add_handler(CommandHandler("pending", pending_cmd))
    app.add_handler(CommandHandler("approve", approve_cmd))
    app.add_handler(CommandHandler("reject", reject_cmd))
    app.add_handler(MessageHandler(filters.COMMAND, unknown))
    print("Bot running..."); app.run_polling(close_loop=False)

if __name__ == "__main__":
    main()
