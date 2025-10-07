import psycopg2
import base64
import binascii
import imghdr
from datetime import datetime

DB_CONFIG = {
    "dbname": "fidsor",
    "user": "odoo",
    "password": "odoo",
    "host": "localhost",
    "port": "5432"
}

def get_conn():
    """Return a new database connection."""
    return psycopg2.connect(**DB_CONFIG)

# ---------------- User / Employee ---------------- #

def get_user_by_login(login):
    """Fetch user info by login."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT u.id, u.login, u.password, p.name, p.email, p.phone, p.mobile
        FROM res_users u
        LEFT JOIN res_partner p ON u.partner_id = p.id
        WHERE u.login = %s
        LIMIT 1
    """, (login,))
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row

def get_employee_full_by_user(user_id):
    """
    Fetch full employee details by user_id including image.
    Returns a dict or None if employee not found.
    """
    conn = get_conn()
    cur = conn.cursor()

    # Employee details
    cur.execute("""
        SELECT e.id, e.name, e.job_title, e.work_phone, e.work_email,
               e.private_street, e.private_city, e.identification_id,
               e.certificate, e.study_school, e.emergency_contact,
               e.emergency_phone, e.employee_type
        FROM hr_employee e
        WHERE e.user_id = %s
        LIMIT 1
    """, (user_id,))
    emp_row = cur.fetchone()

    if not emp_row:
        cur.close()
        conn.close()
        return None

    emp_columns = [
        "employee_id", "name", "job_title", "work_phone", "work_email",
        "private_street", "private_city", "identification_id", "certificate",
        "study_school", "emergency_contact", "emergency_phone", "employee_type"
    ]
    employee = dict(zip(emp_columns, emp_row))

    # Employee image from ir_attachment
    cur.execute("""
        SELECT db_datas
        FROM ir_attachment
        WHERE res_model = 'hr.employee'
          AND res_field = 'image_1920'
          AND res_id = %s
        LIMIT 1
    """, (employee["employee_id"],))
    img_row = cur.fetchone()

    if img_row and img_row[0]:
        raw = img_row[0]
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
        try:
            decoded = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            decoded = raw
        employee["image_1920"] = base64.b64encode(decoded).decode("utf-8")
        img_type = imghdr.what(None, decoded)
        employee["image_mime"] = 'image/jpeg' if img_type == 'jpeg' else f'image/{img_type}' if img_type else 'image/jpeg'
    else:
        employee["image_1920"] = None
        employee["image_mime"] = None

    cur.close()
    conn.close()
    return employee

# ---------------- Attendance ---------------- #

def get_attendance_status(employee_id):
    """
    Returns current attendance status: 'in' or 'out'.
    """
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT id, check_in, check_out
        FROM hr_attendance
        WHERE employee_id = %s
        ORDER BY check_in DESC
        LIMIT 1
    """, (employee_id,))
    row = cur.fetchone()
    cur.close()
    conn.close()

    if not row:
        return "out"
    att_id, check_in, check_out = row
    return "in" if check_in and not check_out else "out"

def toggle_attendance(employee_id):
    """
    Toggle attendance: Check In -> Check Out or vice versa.
    RETURNS: (status, message) tuple
    """
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, check_in, check_out
        FROM hr_attendance
        WHERE employee_id = %s
        ORDER BY check_in DESC
        LIMIT 1
    """, (employee_id,))
    row = cur.fetchone()

    if not row or row[2] is not None:
        # No active session → create new check-in
        cur.execute("""
            INSERT INTO hr_attendance (employee_id, check_in)
            VALUES (%s, %s)
            RETURNING id
        """, (employee_id, datetime.now()))
        conn.commit()
        cur.close()
        conn.close()
        return ("in", "✅ Successfully Checked In")
    else:
        # Active session → mark check-out
        attendance_id = row[0]
        cur.execute("""
            UPDATE hr_attendance
            SET check_out = %s
            WHERE id = %s
        """, (datetime.now(), attendance_id))
        conn.commit()
        cur.close()
        conn.close()
        return ("out", "✅ Successfully Checked Out")

def get_attendance_by_employee(employee_id):
    """
    Returns all attendance records for an employee in chronological order.
    Each record: date, check_in, check_out
    """
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT check_in, check_out
        FROM hr_attendance
        WHERE employee_id = %s
        ORDER BY check_in ASC
    """, (employee_id,))
    rows = cur.fetchall()
    cur.close()
    conn.close()

    records = []
    for check_in, check_out in rows:
        records.append({
            "date": check_in.date().isoformat() if check_in else None,
            "check_in": check_in.isoformat() if check_in else None,
            "check_out": check_out.isoformat() if check_out else None
        })
    return {"records": records}

def get_attendance_records(employee_id):
    """
    Returns all attendance records in descending order (latest first)
    Each record: check_in, check_out
    """
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT check_in, check_out
        FROM hr_attendance
        WHERE employee_id = %s
        ORDER BY check_in DESC
    """, (employee_id,))
    rows = cur.fetchall()
    cur.close()
    conn.close()

    result = []
    for r in rows:
        result.append({"check_in": r[0], "check_out": r[1]})
    return result

def get_employee_leaves_db(employee_id):
    conn = get_conn()
    cur = conn.cursor()
    query = """
        SELECT l.id,
               l.holiday_status_id,
               t.name->>'en_US' AS leave_type_name,
               l.state,
               l.request_date_from,
               l.request_date_to,
               l.number_of_days,
               a.number_of_days AS remaining_leaves
        FROM hr_leave l
        LEFT JOIN hr_leave_type t ON l.holiday_status_id = t.id
        LEFT JOIN hr_leave_allocation a
               ON l.employee_id = a.employee_id AND l.holiday_status_id = a.holiday_status_id
        WHERE l.employee_id = %s
        ORDER BY l.request_date_from DESC
    """
    cur.execute(query, (employee_id,))
    rows = cur.fetchall()
    leaves = []
    for r in rows:
        leaves.append({
            "id": r[0],
            # keep leave_type as object for easier frontend rendering
            "leave_type": {"id": r[1], "name": r[2] or "—"},
            "state": r[3],
            "request_date_from": r[4].isoformat() if r[4] else None,
            "request_date_to": r[5].isoformat() if r[5] else None,
            "number_of_days": float(r[6]) if r[6] else None,
            "remaining_leaves": float(r[7]) if r[7] else 0
        })
    cur.close()
    conn.close()
    return leaves
