import base64
import os
import re
import secrets
import smtplib
import sqlite3
from email.message import EmailMessage
from datetime import datetime, timezone
from functools import wraps
from contextlib import contextmanager

import requests
from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from flask_socketio import SocketIO, emit, join_room
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.getenv("DATABASE_PATH", os.path.join(BASE_DIR, "users.db"))
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
BASE_MODEL = os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")
PREMIUM_MODEL = os.getenv("OPENROUTER_PREMIUM_MODEL", "openai/gpt-4o")
DAILY_CHAT_LIMIT = int(os.getenv("DAILY_CHAT_LIMIT", "10"))
MAX_MESSAGE_LENGTH = 4000

app = Flask(__name__)
secret_key = os.getenv("FLASK_SECRET_KEY")
if not secret_key:
    secret_key = secrets.token_urlsafe(48)
    app.logger.warning("FLASK_SECRET_KEY is unset. Sessions reset whenever the app restarts.")
app.secret_key = secret_key
password_reset_serializer = URLSafeTimedSerializer(secret_key)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "false").lower() == "true",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 14,
)
socketio = SocketIO(app, cors_allowed_origins=[])

def _build_cipher():
    key = os.getenv("ENCRYPTION_KEY")
    if not key:
        key = base64.urlsafe_b64encode(__import__("hashlib").sha256(app.secret_key.encode()).digest()).decode()
    try:
        return Fernet(key.encode())
    except Exception as exc:
        raise RuntimeError("ENCRYPTION_KEY must be a valid Fernet key.") from exc

cipher = _build_cipher()

def now_utc():
    return datetime.now(timezone.utc).isoformat()

@contextmanager
def get_db_connection():
    conn = sqlite3.connect(DATABASE, timeout=20)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 20000")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def init_db():
    os.makedirs(os.path.dirname(DATABASE) or ".", exist_ok=True)
    with get_db_connection() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("""CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY, username TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL COLLATE NOCASE,
            password_hash TEXT NOT NULL, is_premium INTEGER NOT NULL DEFAULT 0,
            encrypted_firebase_token TEXT, daily_chat_count INTEGER NOT NULL DEFAULT 0,
            last_chat_date TEXT
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
            content TEXT NOT NULL, role TEXT NOT NULL,
            timestamp TEXT NOT NULL, model TEXT,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS reported_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, reporter_id TEXT NOT NULL,
            user_message TEXT, bot_response TEXT, timestamp TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            FOREIGN KEY(reporter_id) REFERENCES users(id) ON DELETE CASCADE
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_user_time ON chat_history(user_id, id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_reports_user ON reported_messages(reporter_id, timestamp)")
        conn.commit()

init_db()

def encrypt_text(value):
    return cipher.encrypt(value.encode("utf-8")).decode("utf-8")

def decrypt_text(value):
    if not value:
        return ""
    try:
        return cipher.decrypt(value.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError):
        # Earlier releases stored some chat messages as plaintext.
        return value

def save_chat_entry(user_id, content, role, model=None):
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO chat_history (user_id, content, role, timestamp, model) VALUES (?, ?, ?, ?, ?)",
            (user_id, encrypt_text(content), role, now_utc(), model),
        )

def get_chat_history(user_id, limit=16):
    limit = max(1, min(int(limit), 50))
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT content, role FROM chat_history WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    return [
        {"role": "assistant" if row["role"] == "bot" else row["role"], "content": decrypt_text(row["content"])}
        for row in reversed(rows)
    ]

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            if request.is_json or (request.path == "/chat.html" and request.method == "POST"):
                return jsonify(status="error", error="Your session has expired. Please log in again."), 401
            return redirect(url_for("login_page"))
        return view(*args, **kwargs)
    return wrapped

def create_user_session(user):
    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["is_premium"] = bool(user["is_premium"])
    session["companion_model"] = PREMIUM_MODEL if user["is_premium"] else BASE_MODEL

def verify_and_upgrade_password(user, password):
    stored = user["password_hash"]
    if check_password_hash(stored, password):
        return True
    # Upgrade legacy unsalted SHA-256 hashes on the first successful login.
    import hashlib
    legacy_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
    if secrets.compare_digest(stored, legacy_hash):
        with get_db_connection() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(password), user["id"]),
            )
        return True
    return False

def request_value(name):
    payload = request.get_json(silent=True) or {}
    return (request.form.get(name) or payload.get(name) or "").strip()

@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.path in ("/login", "/register", "/chat.html"):
        response.headers["Cache-Control"] = "no-store"
    return response

@app.route("/")
@app.route("/index.html")
def home():
    return send_from_directory(os.path.join(BASE_DIR, "static", "react"), "index.html")

@app.route("/login.html", methods=["GET"])
def login_page():
    if session.get("user_id"):
        return redirect(url_for("chat"))
    return send_from_directory(os.path.join(BASE_DIR, "static", "react"), "index.html")

@app.route("/login", methods=["POST"])
def login_submit():
    identifier = request_value("username") or request_value("email")
    password = request_value("password")
    if not identifier or not password:
        return jsonify(status="error", message="Enter your email/username and password."), 400
    try:
        with get_db_connection() as conn:
            user = conn.execute(
                "SELECT * FROM users WHERE email = ? COLLATE NOCASE OR username = ? COLLATE NOCASE LIMIT 1",
                (identifier, identifier),
            ).fetchone()
        if not user or not verify_and_upgrade_password(user, password):
            return jsonify(status="error", message="The email/username or password is incorrect."), 401
        create_user_session(user)
        return jsonify(status="success", redirect=url_for("chat")), 200
    except sqlite3.Error:
        app.logger.exception("Login database error")
        return jsonify(status="error", message="Unable to sign in right now. Please try again."), 500

@app.route("/register.html", methods=["GET"])
def register_page():
    if session.get("user_id"):
        return redirect(url_for("chat"))
    return send_from_directory(os.path.join(BASE_DIR, "static", "react"), "index.html")

@app.route("/register", methods=["POST"])
def register_submit():
    first = request_value("firstname") or request_value("firstName")
    last = request_value("lastname") or request_value("lastName")
    email = request_value("email").lower()
    password = request_value("password")
    username = request_value("username") or f"{first} {last}".strip()
    if not first or not last or not email or not password:
        return jsonify(status="error", message="Please complete all required fields."), 400
    if len(password) < 8:
        return jsonify(status="error", message="Use a password with at least 8 characters."), 400
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify(status="error", message="Enter a valid email address."), 400
    user_id = "user_" + secrets.token_urlsafe(12)
    try:
        with get_db_connection() as conn:
            conn.execute(
                "INSERT INTO users (id, username, email, password_hash, is_premium) VALUES (?, ?, ?, ?, 0)",
                (user_id, username, email, generate_password_hash(password)),
            )
            user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        create_user_session(user)
        return jsonify(status="success", redirect=url_for("chat")), 201
    except sqlite3.IntegrityError:
        return jsonify(status="error", message="An account with this email already exists. Please sign in."), 409
    except sqlite3.Error:
        app.logger.exception("Registration database error")
        return jsonify(status="error", message="Unable to create your account right now. Please try again."), 500

@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("login_page"))

@app.route("/config.js")
def serve_config():
    return send_from_directory(BASE_DIR, "config.js")

@app.route("/password.html")
def password_page():
    return send_from_directory(os.path.join(BASE_DIR, "static", "react"), "index.html")

@app.route("/forgot-password", methods=["POST"])
def forgot_password():
    payload = request.get_json(silent=True) or {}
    email = (payload.get("email") or request.form.get("email") or "").strip().lower()
    if not email:
        return jsonify(status="error", message="Enter your email address."), 400

    with get_db_connection() as conn:
        user = conn.execute("SELECT email, password_hash FROM users WHERE email = ? COLLATE NOCASE", (email,)).fetchone()

    if user:
        smtp_host = os.getenv("SMTP_HOST")
        smtp_user = os.getenv("SMTP_USER")
        smtp_password = os.getenv("SMTP_PASSWORD")
        sender = os.getenv("SMTP_FROM", smtp_user or "")
        if not all((smtp_host, smtp_user, smtp_password, sender)):
            app.logger.error("Password reset requested but SMTP is not configured.")
            return jsonify(status="error", message="Password reset email is temporarily unavailable. Please contact support."), 503

        token = password_reset_serializer.dumps(
            {"email": user["email"], "password_hash": user["password_hash"]},
            salt="talk-it-out-password-reset",
        )
        reset_url = url_for("reset_password_page", token=token, _external=True)
        message = EmailMessage()
        message["Subject"] = "Reset your Talk It Out password"
        message["From"] = sender
        message["To"] = user["email"]
        message.set_content(
            "We received a request to reset your Talk It Out password. "
            "Open this link within 1 hour to choose a new password:\\n\\n"
            f"{reset_url}\\n\\nIf you did not request this, you can ignore this email."
        )
        try:
            port = int(os.getenv("SMTP_PORT", "587"))
            if port == 465:
                with smtplib.SMTP_SSL(smtp_host, port, timeout=15) as smtp:
                    smtp.login(smtp_user, smtp_password)
                    smtp.send_message(message)
            else:
                with smtplib.SMTP(smtp_host, port, timeout=15) as smtp:
                    smtp.starttls()
                    smtp.login(smtp_user, smtp_password)
                    smtp.send_message(message)
        except (OSError, smtplib.SMTPException):
            app.logger.exception("Could not send password reset email")
            return jsonify(status="error", message="Password reset email could not be sent. Please try again later."), 503

    return jsonify(status="success", message="If an account exists for that email, a password reset link has been sent.")

@app.route("/reset-password", methods=["GET"])
def reset_password_page():
    token = request.args.get("token", "")
    valid = False
    try:
        data = password_reset_serializer.loads(token, salt="talk-it-out-password-reset", max_age=3600)
        with get_db_connection() as conn:
            user = conn.execute("SELECT password_hash FROM users WHERE email = ? COLLATE NOCASE", (data.get("email"),)).fetchone()
        valid = bool(user and user["password_hash"] == data.get("password_hash"))
    except (BadSignature, SignatureExpired, AttributeError, TypeError):
        valid = False
    return send_from_directory(os.path.join(BASE_DIR, "static", "react"), "index.html")

@app.route("/reset-password", methods=["POST"])
def reset_password_submit():
    payload = request.get_json(silent=True) or {}
    token = payload.get("token", "")
    new_password = payload.get("password", "")
    if not isinstance(new_password, str) or len(new_password) < 8:
        return jsonify(status="error", message="Use a password with at least 8 characters."), 400
    try:
        data = password_reset_serializer.loads(token, salt="talk-it-out-password-reset", max_age=3600)
    except (BadSignature, SignatureExpired):
        return jsonify(status="error", message="This reset link is invalid or has expired. Request a new one."), 400

    with get_db_connection() as conn:
        user = conn.execute("SELECT id, password_hash FROM users WHERE email = ? COLLATE NOCASE", (data.get("email"),)).fetchone()
        if not user or user["password_hash"] != data.get("password_hash"):
            return jsonify(status="error", message="This reset link has already been used or is no longer valid."), 400
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), user["id"]),
        )
    return jsonify(status="success", message="Your password has been updated. You can now sign in.")

@app.route("/premium_status")
@login_required
def premium_status():
    with get_db_connection() as conn:
        user = conn.execute(
            "SELECT is_premium, daily_chat_count, last_chat_date FROM users WHERE id = ?",
            (session["user_id"],),
        ).fetchone()
    if not user:
        session.clear()
        return jsonify(status="error", message="Please sign in again."), 401
    today = datetime.now().date().isoformat()
    count = user["daily_chat_count"] if user["last_chat_date"] == today else 0
    premium = bool(user["is_premium"])
    return jsonify(
        is_premium=premium, chat_count=count, chat_limit=DAILY_CHAT_LIMIT,
        current_model=PREMIUM_MODEL if premium else BASE_MODEL,
    )

def reserve_chat_credit(user_id):
    today = datetime.now().date().isoformat()
    with get_db_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = conn.execute(
            "SELECT is_premium, daily_chat_count, last_chat_date FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if not user:
            return None, "account"
        count = user["daily_chat_count"] if user["last_chat_date"] == today else 0
        if not user["is_premium"] and count >= DAILY_CHAT_LIMIT:
            return count, "limit"
        count += 1
        conn.execute(
            "UPDATE users SET daily_chat_count = ?, last_chat_date = ? WHERE id = ?",
            (count, today, user_id),
        )
        return count, bool(user["is_premium"])

def refund_chat_credit(user_id):
    today = datetime.now().date().isoformat()
    with get_db_connection() as conn:
        conn.execute(
            "UPDATE users SET daily_chat_count = CASE WHEN daily_chat_count > 0 THEN daily_chat_count - 1 ELSE 0 END "
            "WHERE id = ? AND last_chat_date = ?",
            (user_id, today),
        )

def detect_urgent_risk(message):
    text = message.lower()
    indicators = (
        "i want to kill myself", "i'm going to kill myself", "i am going to kill myself",
        "i plan to kill myself", "i want to end my life", "i am going to end my life",
        "i'm going to end my life", "i have a plan to hurt myself", "i might hurt myself",
        "i want to hurt someone", "i am going to hurt someone", "i'm going to hurt someone",
        "i have taken an overdose", "i just overdosed", "i am in immediate danger",
    )
    return any(phrase in text for phrase in indicators)

def openrouter_chat(messages, model):
    if not OPENROUTER_API_KEY:
        raise RuntimeError("The AI service is not configured. Please try again later.")
    response = requests.post(
        OPENROUTER_URL,
        headers={
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
            "HTTP-Referer": os.getenv("APP_URL", "https://talk-it-out-90fw.onrender.com"),
            "X-Title": "Talk It Out",
        },
        json={"model": model, "messages": messages, "temperature": 0.7, "max_tokens": 700},
        timeout=(10, 45),
    )
    response.raise_for_status()
    choices = response.json().get("choices") or []
    if not choices:
        raise RuntimeError("The AI service returned an empty response.")
    reply = choices[0].get("message", {}).get("content")
    if not isinstance(reply, str) or not reply.strip():
        raise RuntimeError("The AI service returned an invalid response.")
    return reply.strip()

@app.route("/chat.html", methods=["GET", "POST"])
@login_required
def chat():
    if request.method == "GET":
        return send_from_directory(os.path.join(BASE_DIR, "static", "react"), "index.html")
    payload = request.get_json(silent=True) or {}
    user_input = (payload.get("msg") or "").strip()
    if not user_input:
        return jsonify(error="Please enter a message."), 400
    if len(user_input) > MAX_MESSAGE_LENGTH:
        return jsonify(error=f"Messages must be {MAX_MESSAGE_LENGTH} characters or fewer."), 413

    user_id = session["user_id"]
    model = session.get("companion_model", BASE_MODEL)
    if detect_urgent_risk(user_input):
        reply = (
            "I'm really sorry things feel this heavy. I want you to get support from a real person right now. "
            "If you may act on these thoughts or someone is in immediate danger, contact your local emergency "
            "service or go to the nearest emergency department. If possible, move near someone you trust and "
            "tell them plainly that you need help staying safe. I can stay with you while you reach out."
        )
        save_chat_entry(user_id, user_input, "user", model)
        save_chat_entry(user_id, reply, "assistant", model)
        return jsonify(reply=reply, urgent_support=True)

    count, status = reserve_chat_credit(user_id)
    if status == "account":
        session.clear()
        return jsonify(error="Your account could not be found. Please sign in again."), 401
    if status == "limit":
        return jsonify(error=f"You've reached today's free chat limit ({DAILY_CHAT_LIMIT}). Please come back tomorrow."), 429

    history = get_chat_history(user_id, limit=16)
    system_prompt = (
        "You are Talk It Out, a warm, non-judgmental emotional-support companion. Listen carefully, "
        "validate feelings without exaggerating, ask one thoughtful question when useful, and offer small "
        "practical coping steps only when appropriate. You are not a therapist, doctor, or emergency service; "
        "never diagnose, prescribe, or claim professional credentials. Do not encourage dependency or discourage "
        "human support. For immediate danger, encourage contacting local emergency services and a trusted person. "
        "Keep replies natural, clear, and reasonably concise."
    )
    messages = [{"role": "system", "content": system_prompt}] + history + [
        {"role": "user", "content": user_input}
    ]
    try:
        reply = openrouter_chat(messages, model)
        save_chat_entry(user_id, user_input, "user", model)
        save_chat_entry(user_id, reply, "assistant", model)
        return jsonify(reply=reply, chat_count=count, chat_limit=DAILY_CHAT_LIMIT, is_premium=bool(status))
    except requests.RequestException:
        refund_chat_credit(user_id)
        app.logger.exception("OpenRouter request failed")
        return jsonify(error="I couldn't reach the AI service just now. Please try again shortly."), 503
    except Exception:
        refund_chat_credit(user_id)
        app.logger.exception("Chat generation failed")
        return jsonify(error="Something went wrong while preparing a response. Please try again."), 503

@app.route("/into.html")
@app.route("/game.html")
def public_react_pages():
    return send_from_directory(os.path.join(BASE_DIR, "static", "react"), "index.html")

@app.route("/community.html")
@login_required
def community():
    return send_from_directory(os.path.join(BASE_DIR, "static", "react"), "index.html")

@app.route("/sound.html")
@login_required
def sound():
    return send_from_directory(os.path.join(BASE_DIR, "static", "react"), "index.html")

@app.route("/resources.html")
@login_required
def resources():
    return send_from_directory(os.path.join(BASE_DIR, "static", "react"), "index.html")

@socketio.on("connect")
def socket_connect(auth=None):
    if not session.get("user_id"):
        return False
    join_room(session["user_id"])

@socketio.on("report_message")
def report_message(data):
    user_id = session.get("user_id")
    if not user_id:
        emit("report_confirmed", {"message": "Your session has expired. Please sign in again."})
        return
    data = data or {}
    user_message = str(data.get("user_msg", "")).strip()[:MAX_MESSAGE_LENGTH]
    bot_reply = str(data.get("bot_reply", "")).strip()[:MAX_MESSAGE_LENGTH]
    if not user_message or not bot_reply:
        emit("report_confirmed", {"message": "There is no complete message pair to report."})
        return
    with get_db_connection() as conn:
        conn.execute(
            "INSERT INTO reported_messages (reporter_id, user_message, bot_response, timestamp) VALUES (?, ?, ?, ?)",
            (user_id, encrypt_text(user_message), encrypt_text(bot_reply), now_utc()),
        )
    emit("report_confirmed", {"message": "Thank you. Your report has been submitted for review."})

if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")), debug=False)
