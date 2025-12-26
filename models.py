"""Database models for the product verification system"""
from database import db
from datetime import datetime
import hashlib

def hash_serial(serial_number: str) -> str:
    """Hash a serial number using SHA256"""
    if not serial_number:
        raise ValueError("Serial number cannot be empty")
    return hashlib.sha256(serial_number.strip().encode('utf-8')).hexdigest()

class Serial(db.Model):
    """Product serial number model - serials are stored as hashes"""
    __tablename__ = 'serials'
    
    id = db.Column(db.Integer, primary_key=True)
    serial_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    qr_token = db.Column(db.String(255), unique=True, nullable=False, index=True)
    batch_id = db.Column(db.String(255), nullable=False, index=True)
    product_model = db.Column(db.String(255), nullable=False)
    manufacture_date = db.Column(db.Date, nullable=False)
    warranty_years = db.Column(db.Integer, default=1, nullable=False)  # Warranty duration in years
    is_blocked = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationship to warranty
    warranty = db.relationship('Warranty', backref='serial', uselist=False)
    
    def calculate_warranty_expiry(self, purchase_date):
        """Calculate warranty expiry date based on purchase date and warranty years"""
        try:
            from dateutil.relativedelta import relativedelta
            return purchase_date + relativedelta(years=self.warranty_years)
        except ImportError:
            # Fallback without dateutil
            from datetime import timedelta
            return purchase_date + timedelta(days=365 * self.warranty_years)
    
    def __repr__(self):
        return f'<Serial id={self.id} qr_token={self.qr_token[:8]}... blocked={self.is_blocked}>'
    
    @staticmethod
    def find_by_hash(serial_hash: str):
        """Find serial by hash"""
        return Serial.query.filter_by(serial_hash=serial_hash).first()
    
    @staticmethod
    def find_by_qr_token(qr_token: str):
        """Find serial by QR token"""
        return Serial.query.filter_by(qr_token=qr_token).first()
    
    @staticmethod
    def find_by_serial_or_token(serial_number: str = None, qr_token: str = None):
        """Find serial by either serial number (hashed) or QR token"""
        if qr_token:
            return Serial.find_by_qr_token(qr_token)
        elif serial_number:
            serial_hash = hash_serial(serial_number)
            return Serial.find_by_hash(serial_hash)
        return None

class User(db.Model):
    """User model for warranty registrants"""
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationship to warranties
    warranties = db.relationship('Warranty', backref='user', lazy=True)
    
    def __repr__(self):
        return f'<User id={self.id} email={self.email}>'
    
    @staticmethod
    def find_by_email(email: str):
        """Find user by email"""
        return User.query.filter_by(email=email).first()

class Reseller(db.Model):
    """Reseller store model"""
    __tablename__ = 'resellers'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    location = db.Column(db.String(255), nullable=False)  # Store location/city
    contact_number = db.Column(db.String(50), nullable=False)
    address = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    
    def __repr__(self):
        return f'<Reseller id={self.id} name={self.name}>'

class Warranty(db.Model):
    """E-warranty registration model - one warranty per serial"""
    __tablename__ = 'warranties'
    
    id = db.Column(db.Integer, primary_key=True)
    serial_id = db.Column(db.Integer, db.ForeignKey('serials.id'), unique=True, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)  # Nullable for migration compatibility
    reseller_id = db.Column(db.Integer, db.ForeignKey('resellers.id'), nullable=True)  # Reseller where product was purchased
    customer_name = db.Column(db.String(255), nullable=False)
    email = db.Column(db.String(255), nullable=False, index=True)
    phone = db.Column(db.String(50), nullable=False)
    address = db.Column(db.Text, nullable=False)
    purchase_date = db.Column(db.Date, nullable=False)
    document_path = db.Column(db.String(500), nullable=True)  # Path to uploaded document
    status = db.Column(db.String(50), default='pending', nullable=False)  # pending, approved, rejected
    registered_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationship to reseller
    reseller = db.relationship('Reseller', backref='warranties')
    
    def __repr__(self):
        return f'<Warranty id={self.id} serial_id={self.serial_id} email={self.email}>'
    
    @staticmethod
    def exists_for_serial(serial_id: int) -> bool:
        """Check if warranty already exists for a serial"""
        return Warranty.query.filter_by(serial_id=serial_id).first() is not None
    
    def get_warranty_expiry_date(self):
        """Get warranty expiry date based on purchase date and serial warranty years"""
        if self.serial and self.purchase_date:
            return self.serial.calculate_warranty_expiry(self.purchase_date)
        return None

class AdminUser(db.Model):
    """Admin user model for authentication"""
    __tablename__ = 'admin_users'
    
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    def __repr__(self):
        return f'<AdminUser id={self.id} username={self.username}>'
    
    @staticmethod
    def find_by_username(username: str):
        """Find admin user by username"""
        return AdminUser.query.filter_by(username=username).first()

class AuditLog(db.Model):
    """Audit log for tracking all admin actions"""
    __tablename__ = 'audit_log'
    
    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey('admin_users.id'), nullable=True)
    action = db.Column(db.String(100), nullable=False, index=True)
    details = db.Column(db.Text, nullable=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    
    # Relationship to admin user
    admin = db.relationship('AdminUser', backref='audit_logs')
    
    def __repr__(self):
        return f'<AuditLog id={self.id} action={self.action} timestamp={self.timestamp}>'
    
    @staticmethod
    def log_action(admin_id: int, action: str, details: str = None):
        """Create a new audit log entry"""
        log_entry = AuditLog(
            admin_id=admin_id,
            action=action,
            details=details
        )
        db.session.add(log_entry)
        db.session.commit()
        return log_entry

