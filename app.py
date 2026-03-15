from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_sqlalchemy import SQLAlchemy
import os
from sqlalchemy import text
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
    title = db.Column(db.String(100))
    description = db.Column(db.Text)
    status = db.Column(db.String(20), default="Open")
    username = db.Column(db.String(100))
    email = db.Column(db.String(120))
    phone = db.Column(db.String(30))
    category = db.Column(db.String(50), default="General")
    priority = db.Column(db.String(20), default="Medium")
    deleted_at = db.Column(db.DateTime, nullable=True)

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
# Show only non-deleted tickets
    tickets = Ticket.query.filter(Ticket.deleted_at == None)
    tickets = Ticket.query.all()
    return render_template('dashboard.html', tickets=tickets)

# Submit ticket page
@app.route('/submit', methods=['GET', 'POST'])
def submit_ticket():
    if request.method == 'POST':
        title = request.form['title']
        description = request.form['description']
        username = request.form.get('username')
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
        
        new_ticket = Ticket(title=title, description=description, username=username, email=email, phone=phone, category=category, priority=priority)
        db.session.add(new_ticket)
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
        db.session.commit()
        flash(f'Ticket #{ticket_id} status updated to {new_status}')

    return redirect(url_for('dashboard'))


@app.route('/ticket/<int:ticket_id>/update_category', methods=['POST'])
def update_category(ticket_id):
    if session.get('role') != 'admin':
        flash('Not authorized')
        return redirect(url_for('home'))

    new_category = request.form.get('category')
    ticket = Ticket.query.get(ticket_id)
    if ticket and new_category:
        ticket.category = new_category
        db.session.commit()
        flash(f'Ticket #{ticket_id} category updated to {new_category}')

    return redirect(url_for('dashboard'))


@app.route('/ticket/<int:ticket_id>/update_priority', methods=['POST'])
def update_priority(ticket_id):
    if session.get('role') != 'admin':
        flash('Not authorized')
        return redirect(url_for('home'))

    new_priority = request.form.get('priority')
    ticket = Ticket.query.get(ticket_id)
    if ticket and new_priority:
        ticket.priority = new_priority
        db.session.commit()
        flash(f'Ticket #{ticket_id} priority updated to {new_priority}')

    return redirect(url_for('dashboard'))


@app.route('/ticket/<int:ticket_id>/delete', methods=['POST'])
def delete_ticket(ticket_id):
    if session.get('role') != 'admin':
        flash('Not authorized')
        return redirect(url_for('home'))

    ticket = Ticket.query.get(ticket_id)
    if ticket:
        ticket.deleted_at = datetime.now()
        db.session.commit()
        flash(f'Ticket #{ticket_id} moved to trash')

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
        db.session.commit()
        flash(f'Ticket #{ticket_id} restored')

    return redirect(url_for('trash'))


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
            'username': "VARCHAR(100)",
            'email': "VARCHAR(120)",
            'phone': "VARCHAR(30)",
            'category': "VARCHAR(50)",
            'priority': "VARCHAR(20)",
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
 
