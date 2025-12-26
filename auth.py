"""Admin and User authentication helpers"""
import bcrypt
from functools import wraps
from typing import Optional
from flask import session, jsonify, request
from models import AdminUser, User, db

def hash_password(password: str) -> str:
    """Hash a password using bcrypt"""
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password against a hash"""
    return bcrypt.checkpw(password.encode('utf-8'), password_hash.encode('utf-8'))

def create_admin_user(username: str, password: str) -> AdminUser:
    """Create a new admin user"""
    if AdminUser.find_by_username(username):
        raise ValueError(f"Username {username} already exists")
    
    password_hash = hash_password(password)
    admin = AdminUser(username=username, password_hash=password_hash)
    db.session.add(admin)
    db.session.commit()
    return admin

def authenticate_admin(username: str, password: str) -> Optional[AdminUser]:
    """Authenticate an admin user"""
    admin = AdminUser.find_by_username(username)
    if not admin:
        return None
    
    if verify_password(password, admin.password_hash):
        return admin
    
    return None

def login_admin(admin: AdminUser):
    """Log in an admin user (set session)"""
    session['admin_id'] = admin.id
    session['admin_username'] = admin.username
    session.permanent = True

def logout_admin():
    """Log out the current admin user"""
    session.pop('admin_id', None)
    session.pop('admin_username', None)

def get_current_admin() -> Optional[AdminUser]:
    """Get the currently logged-in admin user"""
    admin_id = session.get('admin_id')
    if not admin_id:
        return None
    
    return AdminUser.query.get(admin_id)

def admin_required(f):
    """Decorator to require admin authentication"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        admin = get_current_admin()
        if not admin:
            if request.is_json:
                return jsonify({'error': 'Authentication required'}), 401
            return jsonify({'error': 'Authentication required'}), 401
        return f(*args, **kwargs)
    return decorated_function

# User authentication functions
def create_user(email: str, password: str) -> User:
    """Create a new user"""
    if User.find_by_email(email):
        raise ValueError(f"User with email {email} already exists")
    
    password_hash = hash_password(password)
    user = User(email=email, password_hash=password_hash)
    db.session.add(user)
    db.session.commit()
    return user

def authenticate_user(email: str, password: str) -> Optional[User]:
    """Authenticate a user"""
    user = User.find_by_email(email)
    if not user:
        return None
    
    if verify_password(password, user.password_hash):
        return user
    
    return None

def login_user(user: User):
    """Log in a user (set session)"""
    session['user_id'] = user.id
    session['user_email'] = user.email
    session.permanent = True

def logout_user():
    """Log out the current user"""
    session.pop('user_id', None)
    session.pop('user_email', None)

def get_current_user() -> Optional[User]:
    """Get the currently logged-in user"""
    user_id = session.get('user_id')
    if not user_id:
        return None
    
    return User.query.get(user_id)

def user_required(f):
    """Decorator to require user authentication"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = get_current_user()
        if not user:
            if request.is_json:
                return jsonify({'error': 'Authentication required'}), 401
            return jsonify({'error': 'Authentication required'}), 401
        return f(*args, **kwargs)
    return decorated_function

