import os
from functools import wraps
from datetime import date, timedelta, datetime
from werkzeug.utils import secure_filename

from flask import Flask, render_template, redirect, request, session, url_for, jsonify, flash
from authlib.integrations.flask_client import OAuth
from dotenv import load_dotenv
from werkzeug.middleware.proxy_fix import ProxyFix

from db import init_db, get_conn

if not os.getenv("RAILWAY_ENVIRONMENT"):
    load_dotenv()

app_secret = os.getenv("APP_SECRET")

# --- KONFIGURASI UMUM ---
UPLOAD_FOLDER = 'static/uploads'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'pdf', 'doc', 'docx', 'txt', 'zip', 'rar'}

# --- app config ---
app = Flask(__name__, template_folder="templates")
app.secret_key = app_secret if app_secret else "dev_secret_key"

# Required for auth state cookie to be sent via the auth flow behind proxies
app.config["SESSION_COOKIE_SAMESITE"] = "None"
app.config["SESSION_COOKIE_SECURE"] = True

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size

# Trust the proxy headers (so Flask knows the original scheme is https)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

init_db()

# --- Auth0 config ---
AUTH0_DOMAIN = os.getenv("AUTH0_DOMAIN")
AUTH0_CLIENT_ID = os.getenv("AUTH0_CLIENT_ID")
AUTH0_CLIENT_SECRET = os.getenv("AUTH0_CLIENT_SECRET")
AUTH0_CALLBACK_URL = os.getenv("AUTH0_CALLBACK_URL")

oauth = OAuth(app)
auth0 = oauth.register(
    "auth0",
    client_id=AUTH0_CLIENT_ID,
    client_secret=AUTH0_CLIENT_SECRET,
    client_kwargs={"scope": "openid profile email"},
    server_metadata_url=f"https://{AUTH0_DOMAIN}/.well-known/openid-configuration"
)

# ------------------ helpers ------------------
def allowed_file(filename):
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def save_user_if_not_exists(email, name=None, picture=None, role="student", major=None):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE email=?", (email,))
    row = cur.fetchone()
    if not row:
        cur.execute("INSERT INTO users (email, name, picture, role, major) VALUES (?, ?, ?, ?, ?)",
                    (email, name, picture, role, major))
        conn.commit()
    conn.close()

def get_user_by_email(email):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE email=?", (email,))
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else None

# ------------------ auth decorators ------------------
def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if 'user' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return wrapper

def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if 'user' not in session:
                return jsonify({"error": "unauthenticated"}), 401
            
            role_claim = session['user'].get('role') or session['user'].get('https://elearning.com/role')
            
            if not role_claim:
                db_user = get_user_by_email(session['user'].get('email'))
                if db_user:
                    role_claim = db_user.get('role')
                    session['user']['role'] = role_claim
            
            if not role_claim:
                return jsonify({"error": "role not found"}), 403
            
            if role_claim not in roles:
                return jsonify({"error": "forbidden", "required": roles}), 403
            return f(*args, **kwargs)
        return wrapper
    return decorator

# ------------------ web routes ------------------

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/login')
def login():
    callback_url = url_for('callback', _external=True, _scheme='https')
    app.logger.info("Auth redirect_uri -> %s", callback_url)
    return auth0.authorize_redirect(redirect_uri=callback_url)

@app.route('/callback')
def callback():
    token = auth0.authorize_access_token()
    userinfo = token.get('userinfo') or auth0.parse_id_token(token)
    email = userinfo.get('email')
    name = userinfo.get('name')
    picture = userinfo.get('picture')
    role_claim = userinfo.get('https://elearning.com/role') or userinfo.get('role')
    
    # Map old roles to new roles if needed
    if role_claim == 'user':
        role_claim = 'student'
    elif role_claim == 'manager':
        role_claim = 'dosen'
    
    save_user_if_not_exists(email, name, picture, role_claim or 'student')
    db_user = get_user_by_email(email)
    
    session['user'] = dict(userinfo)
    
    if db_user:
        session['user']['id'] = db_user['id']
        session['user']['role'] = db_user.get('role')
        session['user']['major'] = db_user.get('major')
    elif role_claim:
        session['user']['role'] = role_claim
    else:
        session['user']['role'] = 'student'
    
    role = session['user'].get('role')
    
    if role == 'admin':
        return redirect('/admin_dashboard')
    elif role == 'dosen':
        return redirect('/dosen_dashboard')
    else:
        return redirect('/student_dashboard')

@app.route('/logout')
def logout():
    session.clear()
    return_to = url_for('index', _external=True, _scheme='https')
    return redirect(f"https://{AUTH0_DOMAIN}/v2/logout?client_id={AUTH0_CLIENT_ID}&returnTo={return_to}")

# ------------------ Student Dashboard ------------------
@app.route('/student_dashboard')
@login_required
def student_dashboard():
    user_id = session['user'].get('id')
    if not user_id:
        flash('ID pengguna tidak ditemukan. Silakan login kembali.', 'danger')
        return redirect(url_for('logout'))

    conn = get_conn()
    cur = conn.cursor()
    
    # Get enrolled courses
    cur.execute("""
        SELECT c.*, u.name as dosen_name, u.picture as dosen_picture,
               COUNT(DISTINCT e.student_id) as student_count
        FROM courses c
        JOIN users u ON c.dosen_id = u.id
        LEFT JOIN enrollments e ON c.id = e.course_id
        WHERE c.id IN (SELECT course_id FROM enrollments WHERE student_id = ?)
        GROUP BY c.id
        ORDER BY c.created_at DESC
    """, (user_id,))
    enrolled_courses = [dict(row) for row in cur.fetchall()]
    
    # Get recent courses (last accessed)
    recent_courses = enrolled_courses[:4] if len(enrolled_courses) > 4 else enrolled_courses
    
    # Get assignments with due dates
    cur.execute("""
        SELECT a.*, c.name as course_name, c.code as course_code,
               s.id as submission_id, s.score, s.submitted_at
        FROM assignments a
        JOIN courses c ON a.course_id = c.id
        LEFT JOIN submissions s ON a.id = s.assignment_id AND s.student_id = ?
        WHERE c.id IN (SELECT course_id FROM enrollments WHERE student_id = ?)
        ORDER BY a.due_date ASC
        LIMIT 10
    """, (user_id, user_id))
    assignments = [dict(row) for row in cur.fetchall()]
    
    # Get upcoming assignments (not submitted yet)
    upcoming_assignments = [a for a in assignments if not a['submission_id'] and a['due_date']]
    
    # Get task progress (assignments for this student)
    cur.execute("""
        SELECT a.id, a.title, a.max_score,
               COUNT(CASE WHEN s.student_id = ? THEN 1 END) as my_submissions,
               COUNT(CASE WHEN s.student_id = ? AND s.score IS NOT NULL THEN 1 END) as graded_submissions
        FROM assignments a
        JOIN courses c ON a.course_id = c.id
        LEFT JOIN submissions s ON a.id = s.assignment_id
        WHERE c.id IN (SELECT course_id FROM enrollments WHERE student_id = ?)
        GROUP BY a.id
        HAVING my_submissions > 0
        LIMIT 5
    """, (user_id, user_id, user_id))
    task_progress = [dict(row) for row in cur.fetchall()]
    
    conn.close()
    
    return render_template(
        'student_dashboard.html',
        user=session.get('user'),
        enrolled_courses=enrolled_courses,
        recent_courses=recent_courses,
        assignments=assignments,
        upcoming_assignments=upcoming_assignments,
        task_progress=task_progress
    )

# ------------------ Dosen Dashboard ------------------
@app.route('/dosen_dashboard')
@login_required
@role_required('dosen', 'admin')
def dosen_dashboard():
    user_id = session['user'].get('id')
    if not user_id:
        flash('ID pengguna tidak ditemukan.', 'danger')
        return redirect(url_for('logout'))

    conn = get_conn()
    cur = conn.cursor()
    
    # Get courses taught by this dosen
    cur.execute("""
        SELECT c.*, COUNT(DISTINCT e.student_id) as student_count
        FROM courses c
        LEFT JOIN enrollments e ON c.id = e.course_id
        WHERE c.dosen_id = ?
        GROUP BY c.id
        ORDER BY c.created_at DESC
    """, (user_id,))
    courses = [dict(row) for row in cur.fetchall()]
    
    # Get recent assignments
    cur.execute("""
        SELECT a.*, c.name as course_name, c.code as course_code,
               COUNT(s.id) as submission_count,
               COUNT(CASE WHEN s.score IS NOT NULL THEN 1 END) as graded_count
        FROM assignments a
        JOIN courses c ON a.course_id = c.id
        LEFT JOIN submissions s ON a.id = s.assignment_id
        WHERE c.dosen_id = ?
        GROUP BY a.id
        ORDER BY a.created_at DESC
        LIMIT 10
    """, (user_id,))
    assignments = [dict(row) for row in cur.fetchall()]
    
    conn.close()
    
    return render_template(
        'dosen_dashboard.html',
        user=session.get('user'),
        courses=courses,
        assignments=assignments
    )

# ------------------ Admin Dashboard ------------------
@app.route('/admin_dashboard')
@login_required
@role_required('admin')
def admin_dashboard():
    conn = get_conn()
    cur = conn.cursor()
    
    # Get all courses
    cur.execute("""
        SELECT c.*, u.name as dosen_name,
               COUNT(DISTINCT e.student_id) as student_count
        FROM courses c
        JOIN users u ON c.dosen_id = u.id
        LEFT JOIN enrollments e ON c.id = e.course_id
        GROUP BY c.id
        ORDER BY c.created_at DESC
    """)
    courses = [dict(row) for row in cur.fetchall()]
    
    # Get all users
    cur.execute("SELECT id, email, name, role, major FROM users ORDER BY created_at DESC")
    users = [dict(row) for row in cur.fetchall()]
    
    # Get statistics
    cur.execute("SELECT COUNT(*) as total FROM users WHERE role='student'")
    total_students = cur.fetchone()['total']
    
    cur.execute("SELECT COUNT(*) as total FROM users WHERE role='dosen'")
    total_dosen = cur.fetchone()['total']
    
    cur.execute("SELECT COUNT(*) as total FROM courses")
    total_courses = cur.fetchone()['total']
    
    conn.close()
    
    return render_template(
        'admin_dashboard.html',
        user=session.get('user'),
        courses=courses,
        users=users,
        total_students=total_students,
        total_dosen=total_dosen,
        total_courses=total_courses
    )

# ------------------ Course Routes ------------------
@app.route('/course/<int:course_id>')
@login_required
def course_detail(course_id):
    user_id = session['user'].get('id')
    user_role = session['user'].get('role')
    
    conn = get_conn()
    cur = conn.cursor()
    
    # Get course details
    cur.execute("""
        SELECT c.*, u.name as dosen_name, u.picture as dosen_picture, u.email as dosen_email
        FROM courses c
        JOIN users u ON c.dosen_id = u.id
        WHERE c.id = ?
    """, (course_id,))
    course = cur.fetchone()
    
    if not course:
        conn.close()
        flash('Kelas tidak ditemukan.', 'danger')
        return redirect(url_for('student_dashboard' if user_role == 'student' else 'dosen_dashboard'))
    
    course = dict(course)
    
    # Check if student is enrolled or is dosen/admin
    if user_role == 'student':
        cur.execute("SELECT * FROM enrollments WHERE student_id=? AND course_id=?", (user_id, course_id))
        if not cur.fetchone():
            conn.close()
            flash('Anda tidak terdaftar di kelas ini.', 'danger')
            return redirect(url_for('student_dashboard'))
    
    # Get announcements
    cur.execute("""
        SELECT a.*, u.name as creator_name, u.picture as creator_picture
        FROM announcements a
        JOIN users u ON a.created_by = u.id
        WHERE a.course_id = ?
        ORDER BY a.created_at DESC
        LIMIT 10
    """, (course_id,))
    announcements = [dict(row) for row in cur.fetchall()]
    
    # Get assignments
    cur.execute("""
        SELECT a.*, 
               COUNT(s.id) as submission_count,
               COUNT(CASE WHEN s.student_id = ? THEN 1 END) as my_submission
        FROM assignments a
        LEFT JOIN submissions s ON a.id = s.assignment_id
        WHERE a.course_id = ?
        GROUP BY a.id
        ORDER BY a.due_date ASC, a.created_at DESC
    """, (user_id, course_id))
    assignments = [dict(row) for row in cur.fetchall()]
    
    # Get materials
    cur.execute("""
        SELECT * FROM materials
        WHERE course_id = ?
        ORDER BY created_at DESC
    """, (course_id,))
    materials = [dict(row) for row in cur.fetchall()]
    
    # Get enrolled students (for dosen/admin)
    enrolled_students = []
    if user_role in ['dosen', 'admin'] or course['dosen_id'] == user_id:
        cur.execute("""
            SELECT u.id, u.name, u.email, u.picture, e.enrolled_at
            FROM enrollments e
            JOIN users u ON e.student_id = u.id
            WHERE e.course_id = ?
            ORDER BY e.enrolled_at DESC
        """, (course_id,))
        enrolled_students = [dict(row) for row in cur.fetchall()]
    
    conn.close()
    
    return render_template(
        'course_detail.html',
        user=session.get('user'),
        course=course,
        announcements=announcements,
        assignments=assignments,
        materials=materials,
        enrolled_students=enrolled_students
    )

@app.route('/create_course', methods=['GET', 'POST'])
@login_required
@role_required('dosen', 'admin')
def create_course():
    if request.method == 'POST':
        code = request.form.get('code')
        name = request.form.get('name')
        description = request.form.get('description')
        schedule_day = request.form.get('schedule_day')
        schedule_time = request.form.get('schedule_time')
        room = request.form.get('room')
        dosen_id = session['user'].get('id')
        
        conn = get_conn()
        cur = conn.cursor()
        
        # Check if code already exists
        cur.execute("SELECT id FROM courses WHERE code=?", (code,))
        if cur.fetchone():
            conn.close()
            flash('Kode kelas sudah digunakan.', 'danger')
            return render_template('create_course.html', user=session.get('user'))
        
        cur.execute("""
            INSERT INTO courses (code, name, description, dosen_id, schedule_day, schedule_time, room)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (code, name, description, dosen_id, schedule_day, schedule_time, room))
        conn.commit()
        course_id = cur.lastrowid
        conn.close()
        
        flash('Kelas berhasil dibuat.', 'success')
        return redirect(url_for('course_detail', course_id=course_id))
    
    return render_template('create_course.html', user=session.get('user'))

@app.route('/edit_course/<int:course_id>', methods=['GET', 'POST'])
@login_required
@role_required('dosen', 'admin')
def edit_course(course_id):
    user_id = session['user'].get('id')
    user_role = session['user'].get('role')
    
    conn = get_conn()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM courses WHERE id=?", (course_id,))
    course = cur.fetchone()
    
    if not course:
        conn.close()
        flash('Kelas tidak ditemukan.', 'danger')
        return redirect(url_for('dosen_dashboard'))
    
    course = dict(course)
    
    # Check if user is the dosen or admin
    if user_role != 'admin' and course['dosen_id'] != user_id:
        conn.close()
        flash('Anda tidak memiliki akses untuk mengedit kelas ini.', 'danger')
        return redirect(url_for('dosen_dashboard'))
    
    if request.method == 'POST':
        code = request.form.get('code')
        name = request.form.get('name')
        description = request.form.get('description')
        schedule_day = request.form.get('schedule_day')
        schedule_time = request.form.get('schedule_time')
        room = request.form.get('room')
        
        # Check if code already exists (excluding current course)
        cur.execute("SELECT id FROM courses WHERE code=? AND id!=?", (code, course_id))
        if cur.fetchone():
            conn.close()
            flash('Kode kelas sudah digunakan.', 'danger')
            return render_template('edit_course.html', user=session.get('user'), course=course)
        
        cur.execute("""
            UPDATE courses 
            SET code=?, name=?, description=?, schedule_day=?, schedule_time=?, room=?
            WHERE id=?
        """, (code, name, description, schedule_day, schedule_time, room, course_id))
        conn.commit()
        conn.close()
        
        flash('Kelas berhasil diperbarui.', 'success')
        return redirect(url_for('course_detail', course_id=course_id))
    
    conn.close()
    return render_template('edit_course.html', user=session.get('user'), course=course)

@app.route('/enroll_course/<int:course_id>', methods=['POST'])
@login_required
def enroll_course(course_id):
    user_id = session['user'].get('id')
    user_role = session['user'].get('role')
    
    if not user_id:
        flash('ID pengguna tidak ditemukan. Silakan login kembali.', 'danger')
        return redirect(url_for('logout'))
    
    if user_role != 'student':
        flash('Hanya siswa yang dapat mendaftar ke kelas.', 'danger')
        return redirect(url_for('student_dashboard'))
    
    conn = get_conn()
    cur = conn.cursor()
    
    # Check if already enrolled
    cur.execute("SELECT * FROM enrollments WHERE student_id=? AND course_id=?", (user_id, course_id))
    if cur.fetchone():
        conn.close()
        flash('Anda sudah terdaftar di kelas ini.', 'warning')
        return redirect(url_for('course_detail', course_id=course_id))
    
    cur.execute("INSERT INTO enrollments (student_id, course_id) VALUES (?, ?)", (user_id, course_id))
    conn.commit()
    conn.close()
    
    flash('Berhasil mendaftar ke kelas.', 'success')
    return redirect(url_for('course_detail', course_id=course_id))

# ------------------ Assignment Routes ------------------
@app.route('/assignment/<int:assignment_id>')
@login_required
def assignment_detail(assignment_id):
    user_id = session['user'].get('id')
    user_role = session['user'].get('role')
    
    conn = get_conn()
    cur = conn.cursor()
    
    cur.execute("""
        SELECT a.*, c.name as course_name, c.code as course_code, c.dosen_id
        FROM assignments a
        JOIN courses c ON a.course_id = c.id
        WHERE a.id = ?
    """, (assignment_id,))
    assignment = cur.fetchone()
    
    if not assignment:
        conn.close()
        flash('Tugas tidak ditemukan.', 'danger')
        return redirect(url_for('student_dashboard' if user_role == 'student' else 'dosen_dashboard'))
    
    assignment = dict(assignment)
    
    # Check access
    if user_role == 'student':
        cur.execute("SELECT * FROM enrollments WHERE student_id=? AND course_id=?", (user_id, assignment['course_id']))
        if not cur.fetchone():
            conn.close()
            flash('Anda tidak terdaftar di kelas ini.', 'danger')
            return redirect(url_for('student_dashboard'))
    
    # Get submission (for student)
    submission = None
    if user_role == 'student':
        cur.execute("SELECT * FROM submissions WHERE assignment_id=? AND student_id=?", (assignment_id, user_id))
        submission_row = cur.fetchone()
        if submission_row:
            submission = dict(submission_row)
    
    # Get all submissions (for dosen)
    submissions = []
    if user_role in ['dosen', 'admin'] or assignment['dosen_id'] == user_id:
        cur.execute("""
            SELECT s.*, u.name as student_name, u.email as student_email, u.picture as student_picture
            FROM submissions s
            JOIN users u ON s.student_id = u.id
            WHERE s.assignment_id = ?
            ORDER BY s.submitted_at DESC
        """, (assignment_id,))
        submissions = [dict(row) for row in cur.fetchall()]
    
    conn.close()
    
    return render_template(
        'assignment_detail.html',
        user=session.get('user'),
        assignment=assignment,
        submission=submission,
        submissions=submissions
    )

@app.route('/create_assignment/<int:course_id>', methods=['GET', 'POST'])
@login_required
@role_required('dosen', 'admin')
def create_assignment(course_id):
    user_id = session['user'].get('id')
    user_role = session['user'].get('role')
    
    conn = get_conn()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM courses WHERE id=?", (course_id,))
    course = cur.fetchone()
    
    if not course:
        conn.close()
        flash('Kelas tidak ditemukan.', 'danger')
        return redirect(url_for('dosen_dashboard'))
    
    course = dict(course)
    
    # Check if user is the dosen or admin
    if user_role != 'admin' and course['dosen_id'] != user_id:
        conn.close()
        flash('Anda tidak memiliki akses untuk membuat tugas di kelas ini.', 'danger')
        return redirect(url_for('dosen_dashboard'))
    
    if request.method == 'POST':
        title = request.form.get('title')
        description = request.form.get('description')
        due_date = request.form.get('due_date')
        max_score = int(request.form.get('max_score', 100))
        
        cur.execute("""
            INSERT INTO assignments (course_id, title, description, due_date, max_score)
            VALUES (?, ?, ?, ?, ?)
        """, (course_id, title, description, due_date, max_score))
        conn.commit()
        assignment_id = cur.lastrowid
        conn.close()
        
        flash('Tugas berhasil dibuat.', 'success')
        return redirect(url_for('assignment_detail', assignment_id=assignment_id))
    
    conn.close()
    return render_template('create_assignment.html', user=session.get('user'), course=course)

@app.route('/submit_assignment/<int:assignment_id>', methods=['POST'])
@login_required
def submit_assignment(assignment_id):
    user_id = session['user'].get('id')
    user_role = session['user'].get('role')
    
    # Validasi user_id
    if not user_id:
        flash('ID pengguna tidak ditemukan. Silakan login kembali.', 'danger')
        return redirect(url_for('logout'))
    
    if user_role != 'student':
        flash('Hanya siswa yang dapat mengumpulkan tugas.', 'danger')
        return redirect(url_for('assignment_detail', assignment_id=assignment_id))
    
    conn = get_conn()
    cur = conn.cursor()
    
    try:
        # Check if student is enrolled
        cur.execute("""
            SELECT a.course_id FROM assignments a
            WHERE a.id = ?
        """, (assignment_id,))
        assignment = cur.fetchone()
        
        if not assignment:
            conn.close()
            flash('Tugas tidak ditemukan.', 'danger')
            return redirect(url_for('student_dashboard'))
        
        # FIX: Convert Row to dict
        assignment = dict(assignment)
        
        cur.execute("SELECT * FROM enrollments WHERE student_id=? AND course_id=?", (user_id, assignment['course_id']))
        if not cur.fetchone():
            conn.close()
            flash('Anda tidak terdaftar di kelas ini.', 'danger')
            return redirect(url_for('student_dashboard'))
        
        content = request.form.get('content', '').strip()
        if not content:
            conn.close()
            flash('Jawaban tidak boleh kosong.', 'danger')
            return redirect(url_for('assignment_detail', assignment_id=assignment_id))
        
        file_url = None
        
        if 'file' in request.files:
            file = request.files['file']
            if file.filename != '' and allowed_file(file.filename):
                filename = secure_filename(file.filename)
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S_')
                filename = timestamp + filename
                file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(file_path)
                file_url = url_for('static', filename=f'uploads/{filename}')
        
        # Check if submission exists
        cur.execute("SELECT id FROM submissions WHERE assignment_id=? AND student_id=?", (assignment_id, user_id))
        existing = cur.fetchone()
        
        if existing:
            cur.execute("""
                UPDATE submissions 
                SET content=?, file_url=?, submitted_at=CURRENT_TIMESTAMP
                WHERE id=?
            """, (content, file_url, existing['id']))
            flash('Tugas berhasil diperbarui.', 'success')
        else:
            cur.execute("""
                INSERT INTO submissions (assignment_id, student_id, content, file_url, submitted_at)
                VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, (assignment_id, user_id, content, file_url))
            flash('Tugas berhasil dikumpulkan.', 'success')
        
        conn.commit()
        conn.close()
        
    except Exception as e:
        if conn:
            conn.rollback()
            conn.close()
        app.logger.error(f"Error submitting assignment: {e}")
        flash('Terjadi kesalahan saat mengumpulkan tugas.', 'danger')
        return redirect(url_for('assignment_detail', assignment_id=assignment_id))
    
    return redirect(url_for('assignment_detail', assignment_id=assignment_id))

@app.route('/grade_submission/<int:submission_id>', methods=['POST'])
@login_required
@role_required('dosen', 'admin')
def grade_submission(submission_id):
    user_id = session['user'].get('id')
    user_role = session['user'].get('role')
    
    if not user_id:
        flash('ID pengguna tidak ditemukan. Silakan login kembali.', 'danger')
        return redirect(url_for('logout'))
    
    conn = get_conn()
    cur = conn.cursor()
    
    try:
        cur.execute("""
            SELECT s.*, a.course_id, a.dosen_id
            FROM submissions s
            JOIN assignments a ON s.assignment_id = a.id
            WHERE s.id = ?
        """, (submission_id,))
        submission = cur.fetchone()
        
        if not submission:
            conn.close()
            flash('Pengumpulan tidak ditemukan.', 'danger')
            return redirect(url_for('dosen_dashboard'))
        
        submission = dict(submission)
        
        # Check if user is the dosen or admin
        if user_role != 'admin' and submission['dosen_id'] != user_id:
            conn.close()
            flash('Anda tidak memiliki akses untuk menilai tugas ini.', 'danger')
            return redirect(url_for('dosen_dashboard'))
        
        score = request.form.get('score', type=int)
        feedback = request.form.get('feedback', '')
        
        if score is None or score < 0:
            conn.close()
            flash('Nilai tidak valid.', 'danger')
            return redirect(url_for('assignment_detail', assignment_id=submission['assignment_id']))
        
        cur.execute("""
            UPDATE submissions 
            SET score=?, feedback=?
            WHERE id=?
        """, (score, feedback, submission_id))
        conn.commit()
        conn.close()
        
        flash('Nilai berhasil disimpan.', 'success')
        return redirect(url_for('assignment_detail', assignment_id=submission['assignment_id']))
        
    except Exception as e:
        if conn:
            conn.rollback()
            conn.close()
        app.logger.error(f"Error grading submission: {e}")
        flash('Terjadi kesalahan saat menyimpan nilai.', 'danger')
        return redirect(url_for('dosen_dashboard'))

# ------------------ Material Routes ------------------
@app.route('/add_material/<int:course_id>', methods=['POST'])
@login_required
@role_required('dosen', 'admin')
def add_material(course_id):
    user_id = session['user'].get('id')
    user_role = session['user'].get('role')
    
    if not user_id:
        flash('ID pengguna tidak ditemukan. Silakan login kembali.', 'danger')
        return redirect(url_for('logout'))
    
    conn = get_conn()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM courses WHERE id=?", (course_id,))
    course = cur.fetchone()
    
    if not course:
        conn.close()
        flash('Kelas tidak ditemukan.', 'danger')
        return redirect(url_for('dosen_dashboard'))
    
    course = dict(course)
    
    # Check if user is the dosen or admin
    if user_role != 'admin' and course['dosen_id'] != user_id:
        conn.close()
        flash('Anda tidak memiliki akses untuk menambah materi di kelas ini.', 'danger')
        return redirect(url_for('dosen_dashboard'))
    
    title = request.form.get('title')
    description = request.form.get('description')
    material_type = request.form.get('material_type', 'document')
    file_url = None
    
    if 'file' in request.files:
        file = request.files['file']
        if file.filename != '' and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S_')
            filename = timestamp + filename
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(file_path)
            file_url = url_for('static', filename=f'uploads/{filename}')
    
    cur.execute("""
        INSERT INTO materials (course_id, title, description, file_url, material_type)
        VALUES (?, ?, ?, ?, ?)
    """, (course_id, title, description, file_url, material_type))
    conn.commit()
    conn.close()
    
    flash('Materi berhasil ditambahkan.', 'success')
    return redirect(url_for('course_detail', course_id=course_id))

# ------------------ Announcement Routes ------------------
@app.route('/add_announcement/<int:course_id>', methods=['POST'])
@login_required
@role_required('dosen', 'admin')
def add_announcement(course_id):
    user_id = session['user'].get('id')
    user_role = session['user'].get('role')
    
    if not user_id:
        flash('ID pengguna tidak ditemukan. Silakan login kembali.', 'danger')
        return redirect(url_for('logout'))
    
    conn = get_conn()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM courses WHERE id=?", (course_id,))
    course = cur.fetchone()
    
    if not course:
        conn.close()
        flash('Kelas tidak ditemukan.', 'danger')
        return redirect(url_for('dosen_dashboard'))
    
    course = dict(course)
    
    # Check if user is the dosen or admin
    if user_role != 'admin' and course['dosen_id'] != user_id:
        conn.close()
        flash('Anda tidak memiliki akses untuk membuat pengumuman di kelas ini.', 'danger')
        return redirect(url_for('dosen_dashboard'))
    
    title = request.form.get('title')
    content = request.form.get('content')
    
    cur.execute("""
        INSERT INTO announcements (course_id, title, content, created_by)
        VALUES (?, ?, ?, ?)
    """, (course_id, title, content, user_id))
    conn.commit()
    conn.close()
    
    flash('Pengumuman berhasil dibuat.', 'success')
    return redirect(url_for('course_detail', course_id=course_id))

# ------------------ User Management Routes ------------------
@app.route('/manage_users')
@login_required
@role_required('admin')
def manage_users():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT id, email, name, role, major FROM users ORDER BY created_at DESC")
    users = [dict(row) for row in cur.fetchall()]
    conn.close()
    return render_template('manage_users.html', users=users, user=session.get('user'))

@app.route('/set_role/<int:user_id>/<string:role>', methods=['POST'])
@login_required
@role_required('admin')
def set_role(user_id, role):
    current_user_id = session['user'].get('id')
    if current_user_id and user_id == current_user_id:
        flash('Anda tidak dapat mengubah role akun Anda sendiri.', 'danger')
        return redirect(url_for('manage_users'))
    
    allowed_roles = ['student', 'dosen', 'admin']
    if role not in allowed_roles:
        flash('Role tidak valid.', 'danger')
        return redirect(url_for('manage_users'))
    
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
    conn.commit()
    conn.close()
    flash(f'Pengguna berhasil dijadikan {role.capitalize()}', 'success')
    return redirect(url_for('manage_users'))

@app.route('/delete_user/<int:user_id>', methods=['POST'])
@login_required
@role_required('admin')
def delete_user(user_id):
    current_user_id = session['user'].get('id')
    if current_user_id and user_id == current_user_id:
        flash('Anda tidak dapat menghapus akun Anda sendiri.', 'danger')
        return redirect(url_for('manage_users'))
    
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM users WHERE id=?", (user_id,))
    conn.commit()
    conn.close()
    flash('Pengguna berhasil dihapus', 'warning')
    return redirect(url_for('manage_users'))

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
