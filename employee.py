from flask import Blueprint, jsonify, session, render_template, request
from db import get_conn, get_employee_full_by_user, get_attendance_status, toggle_attendance
from db import get_attendance_by_employee, get_employee_leaves_db
from datetime import datetime, timedelta

bp = Blueprint("employee", __name__)

# ---------------- Existing Code ---------------- #

@bp.route("/api/employee/<int:user_id>")
def employee_api(user_id):
    employee = get_employee_full_by_user(user_id)
    if not employee:
        return jsonify({"error": "Employee not found"}), 404
    
    employee["attendance_status"] = get_attendance_status(employee["employee_id"])
    
    return jsonify({"employee": get_employee_data(employee)})


@bp.route("/employee/<int:user_id>")
def employee_detail(user_id):
    employee = get_employee_full_by_user(user_id)
    if not employee:
        return render_template("employee.html", employee=None, user_id=None)

    employee["attendance_status"] = get_attendance_status(employee["employee_id"])
    return render_template("employee.html", employee=get_employee_data(employee), user_id=user_id)


@bp.route("/api/employee/self")
def employee_self():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Not logged in"}), 401

    employee = get_employee_full_by_user(user_id)
    if not employee:
        return jsonify({"error": "Employee not found"}), 404

    employee["attendance_status"] = get_attendance_status(employee["employee_id"])

    return jsonify({
        "employee": get_employee_data(employee),
        "session_user_id": user_id
    })

# ---------------- Attendance ---------------- #

@bp.route("/api/attendance/check", methods=["POST"])
def attendance_check():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Not logged in"}), 401

    employee = get_employee_full_by_user(user_id)
    if not employee:
        return jsonify({"error": "Employee not found"}), 404

    employee_id = employee["employee_id"]
    # toggle_attendance now returns (status, message)
    new_status, message = toggle_attendance(employee_id)

    return jsonify({"success": True, "status": new_status, "message": message})


@bp.route("/api/attendance/history")
def attendance_history():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Not logged in"}), 401

    employee = get_employee_full_by_user(user_id)
    if not employee:
        return jsonify({"error": "Employee not found"}), 404

    records = get_attendance_by_employee(employee["employee_id"])
    return jsonify(records)

# ---------------- Leaves ---------------- #

@bp.route("/api/leaves")
def leaves_api():
    """Return leave records for a given employee"""
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Not logged in"}), 401

    employee_id = request.args.get("employee_id", type=int)
    if not employee_id:
        employee = get_employee_full_by_user(user_id)
        if not employee:
            return jsonify({"error": "Employee not found"}), 404
        employee_id = employee["employee_id"]

    leaves = get_employee_leaves_db(employee_id)
    return jsonify(leaves)

@bp.route("/api/leaves/types")
def get_leave_types():
    """Return available leave types with remaining balance"""
    employee_id = request.args.get("employee_id", type=int)
    if not employee_id:
        return jsonify({"error": "employee_id required"}), 400

    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT 
            t.id, 
            COALESCE(t.name->>'en_US', t.name::text) AS name,
            COALESCE(a.number_of_days, 0) AS allocated,
            COALESCE(SUM(l.number_of_days), 0) AS used
        FROM hr_leave_type t
        LEFT JOIN hr_leave_allocation a
            ON a.holiday_status_id = t.id AND a.employee_id = %s
        LEFT JOIN hr_leave l
            ON l.holiday_status_id = t.id AND l.employee_id = %s AND l.state IN ('confirm','validate')
        GROUP BY t.id, t.name, a.number_of_days
        ORDER BY t.id
    """, (employee_id, employee_id))
    rows = cur.fetchall()
    cur.close()
    conn.close()

    data = []
    for r in rows:
        allocated = float(r[2] or 0)
        used = float(r[3] or 0)
        remaining = allocated - used
        data.append({
            "id": r[0],
            "name": r[1],
            "allocated": allocated,
            "used": used,
            "remaining": remaining if remaining >= 0 else 0
        })
    return jsonify(data)


@bp.route("/api/leaves/remaining")
def get_remaining_leave():
    """Return remaining leave for selected type"""
    employee_id = request.args.get("employee_id", type=int)
    leave_type_id = request.args.get("type_id", type=int)

    if not all([employee_id, leave_type_id]):
        return jsonify({"error": "Missing params"}), 400

    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT 
            COALESCE(a.number_of_days, 0) AS allocated,
            COALESCE(SUM(l.number_of_days), 0) AS used
        FROM hr_leave_allocation a
        LEFT JOIN hr_leave l
            ON l.holiday_status_id = a.holiday_status_id
            AND l.employee_id = a.employee_id
            AND l.state IN ('confirm','validate')
        WHERE a.employee_id = %s AND a.holiday_status_id = %s
        GROUP BY a.number_of_days
    """, (employee_id, leave_type_id))
    row = cur.fetchone()
    cur.close()
    conn.close()

    allocated = row[0] if row else 0
    used = row[1] if row else 0
    remaining = allocated - used
    return jsonify({"remaining": remaining if remaining >= 0 else 0})

@bp.route("/api/leaves/apply", methods=["POST"])
def apply_leave():
    """Submit a new leave request"""
    data = request.json
    employee_id = data.get("employee_id")
    leave_type_id = data.get("leave_type_id")
    # frontend will send date_from and number_of_days
    date_from = data.get("date_from") or data.get("request_date_from")
    number_of_days = data.get("number_of_days") or data.get("num_days")

    if not all([employee_id, leave_type_id, date_from, number_of_days]):
        return jsonify({"error": "Missing required fields"}), 400

    number_of_days = int(number_of_days)
    date_from_obj = datetime.strptime(date_from, "%Y-%m-%d")
    date_to_obj = date_from_obj + timedelta(days=number_of_days - 1)
    date_to = date_to_obj.strftime("%Y-%m-%d")

    # Check remaining leaves before applying
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
        SELECT 
            COALESCE(a.number_of_days, 0) AS allocated,
            COALESCE(SUM(l.number_of_days), 0) AS used
        FROM hr_leave_allocation a
        LEFT JOIN hr_leave l
            ON l.holiday_status_id = a.holiday_status_id
            AND l.employee_id = a.employee_id
            AND l.state IN ('confirm','validate')
        WHERE a.holiday_status_id = %s AND a.employee_id = %s
        GROUP BY a.number_of_days
    """, (leave_type_id, employee_id))
    row = cur.fetchone()

    allocated = row[0] if row else 0
    used = row[1] if row else 0
    remaining = allocated - used

    if remaining < number_of_days:
        cur.close()
        conn.close()
        return jsonify({
            "error": f"Not enough remaining leaves. Only {remaining} left."
        }), 400

    # Insert new leave
    cur.execute("""
        INSERT INTO hr_leave (employee_id, holiday_status_id, request_date_from, request_date_to, number_of_days, state)
        VALUES (%s, %s, %s, %s, %s, 'confirm')
        RETURNING id
    """, (employee_id, leave_type_id, date_from, date_to, number_of_days))

    leave_id = cur.fetchone()[0]
    conn.commit()
    cur.close()
    conn.close()

    return jsonify({
        "success": True,
        "message": "Leave request submitted successfully",
        "leave_id": leave_id,
        "date_to": date_to
    })


# ---------------- Helper ---------------- #

def get_employee_data(employee):
    return {
        "employee_id": employee.get("employee_id"),
        "name": employee.get("name"),
        "job_title": employee.get("job_title"),
        "work_email": employee.get("work_email"),
        "work_phone": employee.get("work_phone"),
        "certificate": employee.get("certificate"),
        "emergency_contact": employee.get("emergency_contact"),
        "emergency_phone": employee.get("emergency_phone"),
        "identification_id": employee.get("identification_id"),
        "private_city": employee.get("private_city"),
        "private_street": employee.get("private_street"),
        "study_school": employee.get("study_school"),
        "employee_type": employee.get("employee_type"),
        "attendance_status": employee.get("attendance_status"),
        "image_1920": employee.get("image_1920"),
        "image_mime": employee.get("image_mime") or "image/png"
    }
