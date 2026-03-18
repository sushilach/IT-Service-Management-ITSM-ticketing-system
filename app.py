from flask import Flask, render_template, request, redirect, url_for, flash, session, Response
from flask_sqlalchemy import SQLAlchemy
import os
import shutil
from sqlalchemy import text, or_, case
from datetime import datetime, timedelta

# Create Flask app
app = Flask(__name__)

# Secret key for flash messages (override with SECRET_KEY env var in production)
app.secret_key = os.environ.get('SECRET_KEY', 'dev_secret')

# Ensure instance folder exists and use an absolute, Windows-safe DB URI
os.makedirs(app.instance_path, exist_ok=True)
db_file = os.path.abspath(os.path.join(app.instance_path, 'tickets.db')).replace('\\', '/')
app.config['SQLALCHEMY_DATABASE_URI'] = f"sqlite:///{db_file}"
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# Ticket model
class Ticket(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    case_number = db.Column(db.String(20), nullable=True)
    title = db.Column(db.String(100))
    description = db.Column(db.Text)
    status = db.Column(db.String(20), default="Open")
    username = db.Column(db.String(100))
    email = db.Column(db.String(120))
    phone = db.Column(db.String(30))
    category = db.Column(db.String(50), default="General")
    priority = db.Column(db.String(20), default="Medium")
    due_date = db.Column(db.DateTime, nullable=True)
    escalated = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    deleted_at = db.Column(db.DateTime, nullable=True)


class TicketActivity(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey('ticket.id'), nullable=False)
    event_type = db.Column(db.String(30), nullable=False)
    actor = db.Column(db.String(100), nullable=True)
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    ticket = db.relationship('Ticket', backref=db.backref('activities', lazy=True, cascade='all, delete-orphan'))

# Simple ML classifier for category and priority based on keywords
def classify_ticket(title, description):
    """Keyword-based classifier to assign category and priority."""
    text = (title + ' ' + description).lower()
    
    # Category keywords
    categories = {
        'Hardware': ['computer', 'monitor', 'keyboard', 'mouse', 'printer', 'device', 'hardware', 'screen'],
        'Software': ['software', 'app', 'application', 'install', 'uninstall', 'error', 'crash', 'bug', 'program'],
        'Network': ['internet', 'wifi', 'network', 'connection', 'vpn', 'ethernet', 'dns', 'connectivity'],
        'Account': ['password', 'login', 'account', 'permission', 'access', 'forgot', 'authentication'],
    }
    
    category = 'General'
    for cat, keywords in categories.items():
        if any(kw in text for kw in keywords):
            category = cat
            break
    
    # Priority keywords (critical > high > medium)
    priority = 'Medium'
    critical_words = ['urgent', 'critical', 'emergency', 'down', 'outage', 'crash', 'severe', 'immediately']
    high_words = ['important', 'soon', 'asap', 'error', 'issue', 'problem']
    
    if any(word in text for word in critical_words):
        priority = 'Critical'
    elif any(word in text for word in high_words):
        priority = 'High'
    else:
        priority = 'Medium'  # default to Medium if no keywords match
    
    return category, priority


def get_next_case_number():
    """Generate case numbers as TEST001, TEST002, ... independent of existing DB ids."""
    counter_file = os.path.join(app.instance_path, 'case_counter.txt')
    current_value = 0

    if os.path.exists(counter_file):
        try:
            with open(counter_file, 'r', encoding='utf-8') as f:
                current_value = int((f.read() or '0').strip())
        except (ValueError, OSError):
            current_value = 0

    next_value = current_value + 1
    with open(counter_file, 'w', encoding='utf-8') as f:
        f.write(str(next_value))

    return f"TEST{next_value:03d}"


def due_date_for_priority(priority, base_time=None):
    """Return an SLA due date based on ticket priority."""
    base = base_time or datetime.utcnow()
    days_by_priority = {
        'Critical': 1,
        'High': 2,
        'Medium': 4,
        'Low': 7,
    }
    return base + timedelta(days=days_by_priority.get(priority or 'Medium', 4))


def stale_hours_for_priority(priority):
    """Hours of inactivity before auto escalation for each priority."""
    return {
        'Critical': 8,
        'High': 24,
        'Medium': 48,
        'Low': 72,
    }.get(priority or 'Medium', 48)


def log_activity(ticket_id, event_type, message, actor=None):
    activity = TicketActivity(
        ticket_id=ticket_id,
        event_type=event_type,
        actor=actor,
        message=message,
    )
    db.session.add(activity)


def touch_ticket(ticket):
    ticket.updated_at = datetime.utcnow()
    ticket.escalated = False


def apply_stale_escalations():
    """Auto-escalate stale open tickets and log the event."""
    now = datetime.utcnow()
    stale_candidates = Ticket.query.filter(
        Ticket.deleted_at.is_(None),
        Ticket.status.in_(['Open', 'In Progress']),
        Ticket.escalated.is_(False)
    ).all()

    changed = False
    for ticket in stale_candidates:
        reference_time = ticket.updated_at or ticket.created_at or now
        age_hours = (now - reference_time).total_seconds() / 3600
        threshold = stale_hours_for_priority(ticket.priority)

        if age_hours >= threshold:
            ticket.escalated = True
            log_activity(
                ticket.id,
                'escalation',
                f"Auto-escalated after {int(age_hours)}h of inactivity.",
                actor='system'
            )
            changed = True

    if changed:
        db.session.commit()


def build_ticket_query(base_query):
    """Apply dashboard query params for search, filters, and sorting."""
    q = (request.args.get('q') or '').strip()
    status = (request.args.get('status') or '').strip()
    priority = (request.args.get('priority') or '').strip()
    category = (request.args.get('category') or '').strip()
    date_from = (request.args.get('date_from') or '').strip()
    date_to = (request.args.get('date_to') or '').strip()
    sort = (request.args.get('sort') or 'newest').strip()

    query = base_query

    if q:
        like_value = f"%{q}%"
        query = query.filter(or_(
            Ticket.case_number.ilike(like_value),
            Ticket.username.ilike(like_value),
            Ticket.email.ilike(like_value),
            Ticket.title.ilike(like_value),
        ))

    if status:
        query = query.filter(Ticket.status == status)
    if priority:
        query = query.filter(Ticket.priority == priority)
    if category:
        query = query.filter(Ticket.category == category)

    try:
        if date_from:
            start_dt = datetime.strptime(date_from, '%Y-%m-%d')
            query = query.filter(Ticket.created_at >= start_dt)
    except ValueError:
        pass

    try:
        if date_to:
            end_dt = datetime.strptime(date_to, '%Y-%m-%d') + timedelta(days=1)
            query = query.filter(Ticket.created_at < end_dt)
    except ValueError:
        pass

    priority_weight = case(
        (Ticket.priority == 'Critical', 4),
        (Ticket.priority == 'High', 3),
        (Ticket.priority == 'Medium', 2),
        (Ticket.priority == 'Low', 1),
        else_=0,
    )

    if sort == 'oldest':
        query = query.order_by(Ticket.created_at.asc(), Ticket.id.asc())
    elif sort == 'priority':
        query = query.order_by(priority_weight.desc(), Ticket.created_at.desc())
    elif sort == 'due_soon':
        query = query.order_by(Ticket.due_date.asc(), Ticket.created_at.desc())
    else:
        query = query.order_by(Ticket.created_at.desc(), Ticket.id.desc())

    return query

# Home page
@app.route('/')
def home():
    # If not logged in, show login page first
    if not session.get('username'):
        return redirect(url_for('login'))
    return render_template('submit_ticket.html')


@app.before_request
def require_login():
    # Allow access to login, static files
    if request.endpoint in ('login', 'static'):
        return
    if not session.get('username'):
        return redirect(url_for('login'))

@app.route('/dashboard')
def dashboard():
    # Only admin can view dashboard
    if session.get('role') != 'admin':
        flash('Dashboard access restricted to administrators.')
        return redirect(url_for('home'))

    apply_stale_escalations()

    page = request.args.get('page', 1, type=int)
    base_query = Ticket.query.filter(Ticket.deleted_at.is_(None))
    query = build_ticket_query(base_query)
    pagination = query.paginate(page=page, per_page=10, error_out=False)

    return render_template(
        'dashboard.html',
        tickets=pagination.items,
        pagination=pagination,
        now=datetime.utcnow(),
        filters={
            'q': request.args.get('q', ''),
            'status': request.args.get('status', ''),
            'priority': request.args.get('priority', ''),
            'category': request.args.get('category', ''),
            'date_from': request.args.get('date_from', ''),
            'date_to': request.args.get('date_to', ''),
            'sort': request.args.get('sort', 'newest'),
        }
    )

# Submit ticket page
@app.route('/submit', methods=['GET', 'POST'])
def submit_ticket():
    if request.method == 'POST':
        title = request.form['title']
        description = request.form['description']
        username = request.form.get('name') or request.form.get('username')
        email = request.form.get('email')
        phone = request.form.get('phone')

        # Server-side validation for required fields
        if not username or not email:
            error = 'Name and email are required.'
            return render_template('submit_ticket.html', error=error,
                                   title=title, description=description,
                                   username=username, email=email, phone=phone)

        # Use ML classifier to assign category and priority
        category, priority = classify_ticket(title, description)
        case_number = get_next_case_number()
        due_date = due_date_for_priority(priority)
        
        new_ticket = Ticket(
            case_number=case_number,
            title=title,
            description=description,
            username=username,
            email=email,
            phone=phone,
            category=category,
            priority=priority,
            due_date=due_date
        )
        db.session.add(new_ticket)
        db.session.commit()

        log_activity(
            new_ticket.id,
            'created',
            f"Ticket created by {username}.",
            actor=username
        )
        db.session.commit()

        return redirect(url_for('thank_you', ticket_id=new_ticket.id))

    # For GET requests, render the submit form
    return render_template('submit_ticket.html')


# Simple login system (hardcoded credentials for demo)
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = request.form.get('username')
        pwd = request.form.get('password')
        # Demo credentials
        if user == 'admin' and pwd == 'admin':
            session['username'] = user
            session['role'] = 'admin'
            flash('Logged in as admin.')
            return redirect(url_for('dashboard'))
        if user == 'employee' and pwd == 'employee':
            session['username'] = user
            session['role'] = 'employee'
            flash('Logged in as employee.')
            return redirect(url_for('home'))

        flash('Invalid credentials')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out')
    return redirect(url_for('login'))


# Admin-only status update
@app.route('/ticket/<int:ticket_id>/update_status', methods=['POST'])
def update_status(ticket_id):
    if session.get('role') != 'admin':
        flash('Not authorized')
        return redirect(url_for('home'))

    new_status = request.form.get('status')
    ticket = Ticket.query.get(ticket_id)
    if ticket and new_status:
        old_status = ticket.status
        ticket.status = new_status
        touch_ticket(ticket)
        actor = session.get('username') or 'unknown'
        log_activity(
            ticket.id,
            'status',
            f"Status changed from {old_status} to {new_status}.",
            actor=actor
        )
        db.session.commit()
        flash(f'Ticket {ticket.case_number or ticket_id} status updated to {new_status}', 'success')

    return redirect(url_for('dashboard'))


@app.route('/ticket/<int:ticket_id>/update_category', methods=['POST'])
def update_category(ticket_id):
    if session.get('role') != 'admin':
        flash('Not authorized')
        return redirect(url_for('home'))

    new_category = request.form.get('category')
    ticket = Ticket.query.get(ticket_id)
    if ticket and new_category:
        old_category = ticket.category
        ticket.category = new_category
        touch_ticket(ticket)
        actor = session.get('username') or 'unknown'
        log_activity(
            ticket.id,
            'category',
            f"Category changed from {old_category} to {new_category}.",
            actor=actor
        )
        db.session.commit()
        flash(f'Ticket {ticket.case_number or ticket_id} category updated to {new_category}', 'success')

    return redirect(url_for('dashboard'))


@app.route('/ticket/<int:ticket_id>/update_priority', methods=['POST'])
def update_priority(ticket_id):
    if session.get('role') != 'admin':
        flash('Not authorized')
        return redirect(url_for('home'))

    new_priority = request.form.get('priority')
    ticket = Ticket.query.get(ticket_id)
    if ticket and new_priority:
        old_priority = ticket.priority
        ticket.priority = new_priority
        ticket.due_date = due_date_for_priority(new_priority)
        touch_ticket(ticket)
        actor = session.get('username') or 'unknown'
        log_activity(
            ticket.id,
            'priority',
            f"Priority changed from {old_priority} to {new_priority}. Due date recalculated.",
            actor=actor
        )
        db.session.commit()
        flash(f'Ticket {ticket.case_number or ticket_id} priority updated to {new_priority}', 'success')

    return redirect(url_for('dashboard'))


@app.route('/ticket/<int:ticket_id>/delete', methods=['POST'])
def delete_ticket(ticket_id):
    if session.get('role') != 'admin':
        flash('Not authorized')
        return redirect(url_for('home'))

    # Soft-delete only active tickets.
    ticket = Ticket.query.filter(
        Ticket.id == ticket_id,
        Ticket.deleted_at.is_(None)
    ).first()
    if ticket:
        ticket.deleted_at = datetime.now()
        actor = session.get('username') or 'unknown'
        log_activity(
            ticket.id,
            'deleted',
            'Ticket moved to trash.',
            actor=actor
        )
        db.session.commit()
        flash(f'Ticket {ticket.case_number or ticket_id} moved to trash', 'warning')
    else:
        flash(f'Ticket #{ticket_id} is already deleted or was not found', 'warning')

    return redirect(url_for('dashboard'))


@app.route('/trash')
def trash():
    # Only admin can view trash
    if session.get('role') != 'admin':
        flash('Trash access restricted to administrators.')
        return redirect(url_for('home'))

    # Show only deleted tickets from last 15 days
    fifteen_days_ago = datetime.now() - timedelta(days=15)
    deleted_tickets = Ticket.query.filter(
        Ticket.deleted_at != None,
        Ticket.deleted_at >= fifteen_days_ago
    ).all()
    
    # Auto-purge tickets deleted more than 15 days ago
    old_tickets = Ticket.query.filter(
        Ticket.deleted_at != None,
        Ticket.deleted_at < fifteen_days_ago
    ).all()
    for ticket in old_tickets:
        db.session.delete(ticket)
    db.session.commit()
    
    return render_template('trash.html', deleted_tickets=deleted_tickets)


@app.route('/ticket/<int:ticket_id>/restore', methods=['POST'])
def restore_ticket(ticket_id):
    if session.get('role') != 'admin':
        flash('Not authorized')
        return redirect(url_for('home'))

    ticket = Ticket.query.get(ticket_id)
    if ticket and ticket.deleted_at:
        ticket.deleted_at = None
        touch_ticket(ticket)
        actor = session.get('username') or 'unknown'
        log_activity(
            ticket.id,
            'restored',
            'Ticket restored from trash.',
            actor=actor
        )
        db.session.commit()
        flash(f'Ticket {ticket.case_number or ticket_id} restored', 'success')

    return redirect(url_for('trash'))


@app.route('/my-tickets')
def my_tickets():
    if not session.get('username'):
        return redirect(url_for('login'))

    apply_stale_escalations()

    page = request.args.get('page', 1, type=int)
    base_query = Ticket.query.filter(
        Ticket.deleted_at.is_(None),
        Ticket.username == session.get('username')
    )
    query = build_ticket_query(base_query)
    pagination = query.paginate(page=page, per_page=10, error_out=False)

    return render_template(
        'my_tickets.html',
        tickets=pagination.items,
        pagination=pagination,
        now=datetime.utcnow(),
        filters={
            'q': request.args.get('q', ''),
            'status': request.args.get('status', ''),
            'priority': request.args.get('priority', ''),
            'category': request.args.get('category', ''),
            'date_from': request.args.get('date_from', ''),
            'date_to': request.args.get('date_to', ''),
            'sort': request.args.get('sort', 'newest'),
        }
    )


@app.route('/ticket/<int:ticket_id>')
def ticket_detail(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    role = session.get('role')
    username = session.get('username')

    if role != 'admin' and ticket.username != username:
        flash('Not authorized to view this ticket', 'danger')
        return redirect(url_for('home'))

    timeline = TicketActivity.query.filter_by(ticket_id=ticket.id).order_by(TicketActivity.created_at.asc()).all()
    return render_template('ticket_detail.html', ticket=ticket, timeline=timeline, now=datetime.utcnow())


@app.route('/ticket/<int:ticket_id>/comment', methods=['POST'])
def add_comment(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    role = session.get('role')
    username = session.get('username')
    comment = (request.form.get('comment') or '').strip()

    if role != 'admin' and ticket.username != username:
        flash('Not authorized to update this ticket', 'danger')
        return redirect(url_for('home'))

    if not comment:
        flash('Comment cannot be empty', 'warning')
        return redirect(url_for('ticket_detail', ticket_id=ticket.id))

    log_activity(ticket.id, 'comment', comment, actor=username)
    touch_ticket(ticket)
    db.session.commit()
    flash('Comment added', 'success')
    return redirect(url_for('ticket_detail', ticket_id=ticket.id))


def _export_ticket_query():
    base = Ticket.query.filter(Ticket.deleted_at.is_(None))
    if session.get('role') != 'admin':
        base = base.filter(Ticket.username == session.get('username'))
    return build_ticket_query(base)


@app.route('/export/excel')
def export_excel():
    query = _export_ticket_query()
    tickets = query.all()

    rows = [
        '<table border="1"><tr><th>Case No</th><th>Name</th><th>Email</th><th>Phone</th><th>Title</th><th>Description</th><th>Category</th><th>Priority</th><th>Status</th><th>Due Date</th><th>Escalated</th><th>Created At</th></tr>'
    ]
    for ticket in tickets:
        rows.append(
            '<tr>'
            f'<td>{ticket.case_number or f"ID-{ticket.id}"}</td>'
            f'<td>{ticket.username or ""}</td>'
            f'<td>{ticket.email or ""}</td>'
            f'<td>{ticket.phone or ""}</td>'
            f'<td>{ticket.title or ""}</td>'
            f'<td>{ticket.description or ""}</td>'
            f'<td>{ticket.category or ""}</td>'
            f'<td>{ticket.priority or ""}</td>'
            f'<td>{ticket.status or ""}</td>'
            f'<td>{ticket.due_date.strftime("%Y-%m-%d %H:%M") if ticket.due_date else ""}</td>'
            f'<td>{"Yes" if ticket.escalated else "No"}</td>'
            f'<td>{ticket.created_at.strftime("%Y-%m-%d %H:%M") if ticket.created_at else ""}</td>'
            '</tr>'
        )
    rows.append('</table>')
    html_table = ''.join(rows)

    return Response(
        html_table,
        mimetype='application/vnd.ms-excel',
        headers={'Content-Disposition': 'attachment; filename=tickets_export.xls'}
    )


@app.route('/admin/backup', methods=['POST'])
def backup_database():
    if session.get('role') != 'admin':
        flash('Not authorized', 'danger')
        return redirect(url_for('home'))

    backup_dir = os.path.join(app.instance_path, 'backups')
    os.makedirs(backup_dir, exist_ok=True)
    stamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
    backup_path = os.path.join(backup_dir, f'tickets_backup_{stamp}.db')

    db.session.remove()
    db.engine.dispose()
    shutil.copy2(db_file, backup_path)

    flash(f'Backup created: {os.path.basename(backup_path)}', 'success')
    return redirect(url_for('dashboard'))


@app.route('/admin/restore_latest', methods=['POST'])
def restore_latest_backup():
    if session.get('role') != 'admin':
        flash('Not authorized', 'danger')
        return redirect(url_for('home'))

    backup_dir = os.path.join(app.instance_path, 'backups')
    if not os.path.isdir(backup_dir):
        flash('No backup directory found', 'warning')
        return redirect(url_for('dashboard'))

    files = [
        os.path.join(backup_dir, name)
        for name in os.listdir(backup_dir)
        if name.endswith('.db')
    ]
    if not files:
        flash('No backup files found', 'warning')
        return redirect(url_for('dashboard'))

    latest_backup = max(files, key=os.path.getmtime)

    db.session.remove()
    db.engine.dispose()
    shutil.copy2(latest_backup, db_file)

    flash(f'Database restored from {os.path.basename(latest_backup)}', 'success')
    return redirect(url_for('dashboard'))


@app.route('/thankyou/<int:ticket_id>')
def thank_you(ticket_id):
    ticket = Ticket.query.get(ticket_id)
    return render_template('thank_you.html', ticket=ticket)


def ensure_sqlite_columns():
    """Check the actual SQLite table columns and add missing ones using ALTER TABLE.

    This is a minimal, non-destructive migration that only adds the new columns
    so existing deployments don't crash when the model changes.
    """
    table_name = Ticket.__table__.name
    conn = db.engine.connect()
    try:
        res = conn.execute(text(f"PRAGMA table_info('{table_name}')"))
        rows = res.fetchall()
        existing = {row[1] for row in rows}

        # columns we expect to exist
        needed = {
            'case_number': "VARCHAR(20)",
            'username': "VARCHAR(100)",
            'email': "VARCHAR(120)",
            'phone': "VARCHAR(30)",
            'category': "VARCHAR(50)",
            'priority': "VARCHAR(20)",
            'due_date': "DATETIME",
            'escalated': "BOOLEAN DEFAULT 0",
            'created_at': "DATETIME",
            'updated_at': "DATETIME",
            'deleted_at': "DATETIME",
        }

        for col, col_type in needed.items():
            if col not in existing:
                sql = f"ALTER TABLE {table_name} ADD COLUMN {col} {col_type}"
                conn.execute(text(sql))
                print(f"Added missing column: {col}")
    finally:
        conn.close()

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        # Ensure new columns exist in existing SQLite DB (non-destructive)
        ensure_sqlite_columns()
    app.run(debug=True)
 
