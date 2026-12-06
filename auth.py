# auth.py — SQLite user management + session auth

import sqlite3, hashlib, os
from flask import session, redirect, url_for, request
from functools import wraps

DB_PATH = os.getenv("DB_PATH", "gaia.db")

def init_db():
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            username  TEXT UNIQUE NOT NULL,
            password  TEXT NOT NULL,
            role      TEXT NOT NULL DEFAULT 'user',
            device_id TEXT UNIQUE
        )
    """)
    con.commit()
    if not cur.execute("SELECT 1 FROM users").fetchone():
        password = os.environ.get("ADMIN_PASSWORD", "")
        if not password:
            con.close()
            raise RuntimeError("Set a private ADMIN_PASSWORD before first startup")
        _create_user(cur, "admin", password, "admin", None)
        con.commit()
        print("[auth] Admin created from private configuration.")
    con.close()

def hash_pw(pw):
    return hashlib.sha256(pw.encode()).hexdigest()

def _create_user(cur, username, password, role, device_id):
    cur.execute(
        "INSERT INTO users (username,password,role,device_id) VALUES (?,?,?,?)",
        (username, hash_pw(password), role, device_id)
    )

def create_user(username, password, role="user", device_id=None):
    con = sqlite3.connect(DB_PATH)
    try:
        _create_user(con.cursor(), username, password, role, device_id)
        con.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        con.close()

def delete_user(username):
    con = sqlite3.connect(DB_PATH)
    con.execute("DELETE FROM users WHERE username=?", (username,))
    con.commit()
    con.close()

def get_all_users():
    con = sqlite3.connect(DB_PATH)
    rows = con.execute("SELECT id,username,role,device_id FROM users").fetchall()
    con.close()
    return [{"id":r[0],"username":r[1],"role":r[2],"device_id":r[3]} for r in rows]

def verify_user(username, password):
    con = sqlite3.connect(DB_PATH)
    row = con.execute(
        "SELECT role,device_id FROM users WHERE username=? AND password=?",
        (username, hash_pw(password))
    ).fetchone()
    con.close()
    if row:
        return {"username": username, "role": row[0], "device_id": row[1]}
    return None

def login_required(f):
    @wraps(f)
    def wrap(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("login", next=request.path))
        return f(*args, **kwargs)
    return wrap

def admin_required(f):
    @wraps(f)
    def wrap(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("login"))
        if session["user"]["role"] != "admin":
            return "Access denied", 403
        return f(*args, **kwargs)
    return wrap
