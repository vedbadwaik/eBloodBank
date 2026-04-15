from flask import Flask, render_template, request, redirect, url_for, session, flash
import mysql.connector
from functools import wraps
from datetime import datetime

app = Flask(__name__)
app.secret_key = "ebloodcare_secret"

# DATABASE CONNECTION
db = mysql.connector.connect(
    host="localhost",
    user="root",
    password="12345",
    database="ebloodcare"
)

cursor = db.cursor(dictionary=True)


# ==============================
# LOGIN PROTECTION DECORATOR
# ==============================
def login_required(role=None):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if 'user_id' not in session:
                return redirect(url_for('login'))

            if role and session.get('role') != role:
                return "Unauthorized Access"

            return f(*args, **kwargs)
        return wrapper
    return decorator


# ==============================
# HOME
# ==============================
@app.route('/')
def home():
    return render_template("login.html")


# ==============================
# LOGIN
# ==============================
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == "POST":
        email = request.form['email']
        password = request.form['password']

        cursor.execute(
            "SELECT * FROM users WHERE email=%s AND password=%s",
            (email, password)
        )
        user = cursor.fetchone()

        if user:
            session['user_id'] = user['id']
            session['role'] = user['role']
            session['name'] = user['name']

            if user['role'] == "admin":
                return redirect(url_for('admin_dashboard'))
            elif user['role'] == "bloodbank":
                return redirect(url_for('bloodbank_dashboard'))
            elif user['role'] == "hospital":
                return redirect(url_for('hospital_dashboard'))

        return "Invalid Credentials"

    return render_template("login.html")


# ==============================
# LOGOUT
# ==============================
@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


# ==============================
# ADMIN DASHBOARD
# ==============================
@app.route('/admin_dashboard')
@login_required(role="admin")
def admin_dashboard():

    cursor.execute("SELECT * FROM users")
    users = cursor.fetchall()

    cursor.execute("SELECT * FROM requests")
    requests = cursor.fetchall()

    cursor.execute("SELECT * FROM deliveries")
    deliveries = cursor.fetchall()

    return render_template(
        "admin_dashboard.html",
        users=users,
        requests=requests,
        deliveries=deliveries
    )


# ==============================
# BLOODBANK DASHBOARD
# ==============================
@app.route('/bloodbank_dashboard')
@login_required(role="bloodbank")
def bloodbank_dashboard():

    bloodbank_id = session['user_id']

    cursor.execute("""
        SELECT * FROM blood_stock 
        WHERE bloodbank_id=%s
    """, (bloodbank_id,))
    stock = cursor.fetchall()

    # Show only pending requests (Emergency first)
    cursor.execute("""
        SELECT * FROM requests 
        WHERE status='Pending'
        ORDER BY emergency DESC, id ASC
    """)
    requests_data = cursor.fetchall()

    cursor.execute("""
        SELECT * FROM deliveries 
        WHERE bloodbank_id=%s
        ORDER BY dispatch_time DESC
    """, (bloodbank_id,))
    deliveries = cursor.fetchall()

    return render_template(
        "bloodbank_dashboard.html",
        stock=stock,
        requests=requests_data,
        deliveries=deliveries
    )


# ==============================
# ADD STOCK
# ==============================
@app.route('/add_stock', methods=['POST'])
@login_required(role="bloodbank")
def add_stock():

    bloodbank_id = session['user_id']
    blood_group = request.form['blood_group']
    quantity = int(request.form['quantity'])

    cursor.execute("""
        SELECT * FROM blood_stock 
        WHERE bloodbank_id=%s AND blood_group=%s
    """, (bloodbank_id, blood_group))
    existing = cursor.fetchone()

    if existing:
        cursor.execute("""
            UPDATE blood_stock 
            SET quantity = quantity + %s 
            WHERE id=%s
        """, (quantity, existing['id']))
    else:
        cursor.execute("""
            INSERT INTO blood_stock 
            (bloodbank_id, blood_group, quantity)
            VALUES (%s,%s,%s)
        """, (bloodbank_id, blood_group, quantity))

    db.commit()
    return redirect(url_for('bloodbank_dashboard'))


# ==============================
# APPROVE REQUEST
# ==============================
@app.route('/approve/<int:req_id>')
@login_required(role="bloodbank")
def approve(req_id):

    cursor.execute("SELECT * FROM requests WHERE id=%s", (req_id,))
    req = cursor.fetchone()

    if not req:
        return "Request Not Found"

    if req['status'] != "Pending":
        return "Request Already Processed"

    cursor.execute("""
        SELECT * FROM blood_stock
        WHERE bloodbank_id=%s AND blood_group=%s
    """, (session['user_id'], req['blood_group']))

    stock = cursor.fetchone()

    if not stock:
        return f"Stock for {req['blood_group']} not available."

    if stock['quantity'] < req['quantity']:
        return f"Not Enough Stock. Available: {stock['quantity']}"

    # Deduct stock
    cursor.execute("""
        UPDATE blood_stock
        SET quantity = quantity - %s
        WHERE id=%s
    """, (req['quantity'], stock['id']))

    # Update request status
    cursor.execute("""
        UPDATE requests 
        SET status='Approved' 
        WHERE id=%s
    """, (req_id,))

    delivery_type = "Emergency" if req['emergency'] else "Normal"

    # Insert delivery
    cursor.execute("""
        INSERT INTO deliveries 
        (request_id, bloodbank_id, hospital_id,
         dispatch_time, delivery_type,
         temperature, status)
        VALUES (%s,%s,%s,%s,%s,4,'In Transit')
    """, (
        req_id,
        session['user_id'],
        req['hospital_id'],
        datetime.now(),
        delivery_type
    ))

    db.commit()
    return redirect(url_for('bloodbank_dashboard'))


# ==============================
# REJECT REQUEST
# ==============================
@app.route('/reject/<int:req_id>')
@login_required(role="bloodbank")
def reject(req_id):

    cursor.execute("""
        UPDATE requests 
        SET status='Rejected' 
        WHERE id=%s
    """, (req_id,))

    db.commit()
    return redirect(url_for('bloodbank_dashboard'))


# ==============================
# UPDATE TEMPERATURE
# ==============================
@app.route('/update_temperature/<int:delivery_id>', methods=['POST'])
@login_required(role="bloodbank")
def update_temperature(delivery_id):

    temp = float(request.form['temperature'])

    if 2 <= temp <= 6:
        status = "Delivered"
    else:
        status = "Unsafe"

    cursor.execute("""
        UPDATE deliveries
        SET temperature=%s,
            delivery_time=%s,
            status=%s
        WHERE id=%s
    """, (temp, datetime.now(), status, delivery_id))

    db.commit()
    return redirect(url_for('bloodbank_dashboard'))


# ==============================
# HOSPITAL DASHBOARD
# ==============================
@app.route('/hospital_dashboard')
@login_required(role="hospital")
def hospital_dashboard():

    hospital_id = session['user_id']

    cursor.execute("""
        SELECT * FROM requests 
        WHERE hospital_id=%s
        ORDER BY id DESC
    """, (hospital_id,))
    requests_data = cursor.fetchall()

    cursor.execute("""
        SELECT * FROM deliveries 
        WHERE hospital_id=%s
        ORDER BY dispatch_time DESC
    """, (hospital_id,))
    deliveries = cursor.fetchall()

    return render_template(
        "hospital_dashboard.html",
        requests=requests_data,
        deliveries=deliveries
    )


# ==============================
# RAISE REQUEST
# ==============================
@app.route('/raise_request', methods=['POST'])
@login_required(role="hospital")
def raise_request():

    hospital_id = session['user_id']
    blood_group = request.form['blood_group']
    quantity = int(request.form['quantity'])
    emergency = int(request.form['emergency'])

    cursor.execute("""
        INSERT INTO requests 
        (hospital_id, blood_group, quantity, emergency, status)
        VALUES (%s,%s,%s,%s,'Pending')
    """, (hospital_id, blood_group, quantity, emergency))

    db.commit()
    return redirect(url_for('hospital_dashboard'))


# ==============================
# RUN
# ==============================
if __name__ == "__main__":
    app.run(debug=True)
