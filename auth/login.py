from flask import Blueprint, request, jsonify, session
from passlib.hash import pbkdf2_sha512
from db import get_user_by_login

bp = Blueprint("auth", __name__)

@bp.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json() or {}
    username = data.get("username", "").strip()
    password = data.get("password", "")

    if not username or not password:
        return jsonify({"success": False, "message": "Username and password required."}), 400

    row = get_user_by_login(username)
    if not row:
        return jsonify({"success": False, "message": "User not found."}), 404

    user_id, login_name, hashed_pw, full_name, email, phone, mobile = row

    try:
        ok = pbkdf2_sha512.verify(password, hashed_pw)
    except Exception:
        return jsonify({"success": False, "message": "Invalid password format."}), 400

    if not ok:
        return jsonify({"success": False, "message": "Wrong password."}), 401

    # ✅ success
    session["user_id"] = user_id
    return jsonify({
        "success": True,
        "message": "Login successful.",
        "user_id": user_id,
        "full_name": full_name
    })
