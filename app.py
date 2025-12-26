"""Main Flask application for product authenticity verification and e-warranty system"""
from flask import Flask, request, jsonify, send_from_directory, session
from flask_cors import CORS
import os
from werkzeug.utils import secure_filename

# Import our modules
from database import init_db, db
from models import Serial, Warranty, AuditLog, AdminUser, User, Reseller
from import_service import import_csv_data
from reseller_import_service import import_reseller_csv_data
from auth import (
    authenticate_admin, login_admin, logout_admin, get_current_admin, admin_required, create_admin_user,
    create_user, authenticate_user, login_user, logout_user, get_current_user, user_required
)
from rate_limit import init_rate_limiter, PUBLIC_VERIFY_LIMIT
from validators import (
    validate_email, validate_phone, validate_customer_name,
    validate_address, validate_date
)

app = Flask(__name__, instance_relative_config=True)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production')
app.config['UPLOAD_FOLDER'] = os.path.join(app.instance_path, 'uploads')
app.config['WARRANTY_DOCS_FOLDER'] = os.path.join(app.instance_path, 'warranty_docs')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size

# Create uploads directories
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
os.makedirs(app.config['WARRANTY_DOCS_FOLDER'], exist_ok=True)

CORS(app, supports_credentials=True)

# Initialize database
init_db(app)

# Initialize rate limiter
limiter = init_rate_limiter(app)

ALLOWED_EXTENSIONS = {'csv', 'xlsx', 'xls'}
ALLOWED_DOCUMENT_EXTENSIONS = {'pdf', 'png', 'jpg', 'jpeg', 'gif', 'bmp', 'webp'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def allowed_document_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_DOCUMENT_EXTENSIONS

# ============================================================================
# PUBLIC ROUTES
# ============================================================================

@app.route('/')
def index():
    """Serve the main HTML page"""
    return send_from_directory('.', 'index.html')

@app.route('/favicon.ico')
def favicon():
    """Return empty favicon to prevent 404 errors"""
    return '', 204

@app.route('/api/verify', methods=['POST'])
@limiter.limit(PUBLIC_VERIFY_LIMIT)
def verify_product():
    """Public endpoint to verify product authenticity via QR token or serial number"""
    try:
        data = request.json
        if not data:
            return jsonify({'error': 'No data provided'}), 400
        
        qr_token = data.get('qr_token', '').strip() if data.get('qr_token') else None
        serial_number = data.get('serial_number', '').strip() if data.get('serial_number') else None
        
        if not qr_token and not serial_number:
            return jsonify({'error': 'Either qr_token or serial_number must be provided'}), 400
        
        # Find serial by QR token or serial number
        serial = Serial.find_by_serial_or_token(serial_number=serial_number, qr_token=qr_token)
        
        if not serial:
            return jsonify({
                'verified': False,
                'message': 'Product not found. This serial number or QR token is not registered in our system.'
            }), 404
        
        if serial.is_blocked:
            return jsonify({
                'verified': False,
                'message': 'This product has been blocked and cannot be verified.'
            }), 403
        
        return jsonify({
            'verified': True,
            'message': 'Product verified successfully!',
            'product_model': serial.product_model,
            'batch_id': serial.batch_id,
            'manufacture_date': serial.manufacture_date.isoformat() if serial.manufacture_date else None
        })
    
    except Exception as e:
        return jsonify({'error': f'Verification failed: {str(e)}'}), 500

@app.route('/api/register-warranty', methods=['POST'])
@limiter.limit(PUBLIC_VERIFY_LIMIT)
def register_warranty():
    """Register e-warranty with user account creation and document upload"""
    try:
        # Handle form data with file upload
        if 'document' not in request.files:
            return jsonify({'error': 'Document is required'}), 400
        
        file = request.files['document']
        if file.filename == '':
            return jsonify({'error': 'No document file selected'}), 400
        
        if not allowed_document_file(file.filename):
            return jsonify({'error': 'Invalid file type. Only PDF and images are allowed.'}), 400
        
        # Get form data
        qr_token = request.form.get('qr_token', '').strip() if request.form.get('qr_token') else None
        serial_number = request.form.get('serial_number', '').strip() if request.form.get('serial_number') else None
        
        if not qr_token and not serial_number:
            return jsonify({'error': 'Either qr_token or serial_number must be provided'}), 400
        
        # Find serial
        serial = Serial.find_by_serial_or_token(serial_number=serial_number, qr_token=qr_token)
        
        if not serial:
            return jsonify({'error': 'Product not found. Please verify the product first.'}), 404
        
        if serial.is_blocked:
            return jsonify({'error': 'This product has been blocked and cannot be registered.'}), 403
        
        # Check if warranty already exists
        if Warranty.exists_for_serial(serial.id):
            return jsonify({'error': 'Warranty already registered for this product. Each product can only be registered once.'}), 409
        
        # Get and validate form fields
        customer_name = request.form.get('customer_name', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        phone = request.form.get('phone', '').strip()
        address = request.form.get('address', '').strip()
        purchase_date_str = request.form.get('purchase_date', '').strip()
        
        # Check if user is already logged in
        user = get_current_user()
        is_existing_user = user is not None
        
        # If user is logged in, use their email and skip password validation
        if is_existing_user:
            email = user.email  # Use logged-in user's email
            # Password is optional for logged-in users, but if provided, verify it
            if password:
                from auth import verify_password
                if not verify_password(password, user.password_hash):
                    return jsonify({'error': 'Incorrect password'}), 401
        else:
            # For new users, validate email and require password
            is_valid, email = validate_email(email)
            if not is_valid:
                return jsonify({'error': f'Invalid email: {email}'}), 400
            
            if not password or len(password) < 6:
                return jsonify({'error': 'Password must be at least 6 characters'}), 400
        
        # Validate other required fields
        is_valid, name = validate_customer_name(customer_name)
        if not is_valid:
            return jsonify({'error': f'Invalid customer name: {name}'}), 400
        
        is_valid, phone = validate_phone(phone)
        if not is_valid:
            return jsonify({'error': f'Invalid phone: {phone}'}), 400
        
        is_valid, address = validate_address(address)
        if not is_valid:
            return jsonify({'error': f'Invalid address: {address}'}), 400
        
        is_valid, purchase_date = validate_date(purchase_date_str)
        if not is_valid:
            return jsonify({'error': 'Invalid purchase date format. Use YYYY-MM-DD'}), 400
        
        # Get reseller_id if provided
        reseller_id = None
        reseller_id_str = request.form.get('reseller_id', '').strip()
        if reseller_id_str:
            try:
                reseller_id = int(reseller_id_str)
                # Verify reseller exists
                reseller = Reseller.query.filter_by(id=reseller_id, is_active=True).first()
                if not reseller:
                    return jsonify({'error': 'Invalid reseller selected'}), 400
            except (ValueError, TypeError):
                return jsonify({'error': 'Invalid reseller ID'}), 400
        
        # Create or get user (if not already logged in)
        if not is_existing_user:
            user = User.find_by_email(email)
            if not user:
                # Create new user
                try:
                    user = create_user(email, password)
                except ValueError as e:
                    return jsonify({'error': str(e)}), 400
            else:
                # Verify password for existing user
                from auth import verify_password
                if not verify_password(password, user.password_hash):
                    return jsonify({'error': 'Incorrect password for this email'}), 401
        
        # Save document
        filename = secure_filename(f"{serial.id}_{user.id}_{file.filename}")
        document_path = os.path.join(app.config['WARRANTY_DOCS_FOLDER'], filename)
        file.save(document_path)
        relative_document_path = f"warranty_docs/{filename}"
        
        # Create warranty registration
        warranty = Warranty(
            serial_id=serial.id,
            user_id=user.id,
            reseller_id=reseller_id,
            customer_name=name,
            email=email,
            phone=phone,
            address=address,
            purchase_date=purchase_date,
            document_path=relative_document_path,
            status='pending'
        )
        
        db.session.add(warranty)
        db.session.commit()
        
        # Login user (if not already logged in)
        if not is_existing_user:
            login_user(user)
        
        return jsonify({
            'success': True,
            'message': 'Warranty registered successfully!',
            'warranty_id': warranty.id,
            'redirect': '/user/dashboard'
        })
    
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': f'Registration failed: {str(e)}'}), 500

@app.route('/api/warranty-status', methods=['POST'])
@user_required
def warranty_status():
    """User endpoint to check warranty status - only visible to registered user"""
    try:
        user = get_current_user()
        if not user:
            return jsonify({'error': 'Authentication required'}), 401
        
        data = request.json
        if not data:
            return jsonify({'error': 'No data provided'}), 400
        
        qr_token = data.get('qr_token', '').strip() if data.get('qr_token') else None
        serial_number = data.get('serial_number', '').strip() if data.get('serial_number') else None
        
        if not qr_token and not serial_number:
            return jsonify({'error': 'Either qr_token or serial_number must be provided'}), 400
        
        # Find serial
        serial = Serial.find_by_serial_or_token(serial_number=serial_number, qr_token=qr_token)
        
        if not serial:
            return jsonify({'error': 'Product not found'}), 404
        
        # Check warranty status - only if it belongs to current user
        warranty = Warranty.query.filter_by(serial_id=serial.id, user_id=user.id).first()
        
        if warranty:
            expiry_date = warranty.get_warranty_expiry_date()
            return jsonify({
                'registered': True,
                'registration_date': warranty.registered_at.isoformat(),
                'purchase_date': warranty.purchase_date.isoformat() if warranty.purchase_date else None,
                'expiry_date': expiry_date.isoformat() if expiry_date else None,
                'status': warranty.status
            })
        else:
            return jsonify({
                'registered': False,
                'message': 'No warranty registration found for this product'
            })
    
    except Exception as e:
        return jsonify({'error': f'Status check failed: {str(e)}'}), 500

# ============================================================================
# USER ROUTES
# ============================================================================

@app.route('/user/login', methods=['POST'])
def user_login():
    """User login endpoint"""
    try:
        data = request.json
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')
        
        if not email or not password:
            return jsonify({'error': 'Email and password required'}), 400
        
        user = authenticate_user(email, password)
        if not user:
            return jsonify({'error': 'Invalid credentials'}), 401
        
        login_user(user)
        return jsonify({
            'success': True,
            'message': 'Login successful',
            'email': user.email
        })
    
    except Exception as e:
        return jsonify({'error': f'Login failed: {str(e)}'}), 500

@app.route('/user/logout', methods=['POST'])
@user_required
def user_logout():
    """User logout endpoint"""
    logout_user()
    return jsonify({'success': True, 'message': 'Logged out successfully'})

@app.route('/user/dashboard')
def user_dashboard():
    """Serve user dashboard HTML"""
    return send_from_directory('.', 'user_dashboard.html')

@app.route('/api/user/current', methods=['GET'])
def get_current_user_info():
    """Get current logged-in user information (public endpoint, returns null if not logged in)"""
    try:
        user = get_current_user()
        if not user:
            return jsonify({'user': None})
        
        # Get user's most recent warranty to extract details
        latest_warranty = Warranty.query.filter_by(user_id=user.id).order_by(Warranty.registered_at.desc()).first()
        
        user_info = {
            'id': user.id,
            'email': user.email,
            'name': latest_warranty.customer_name if latest_warranty else None,
            'phone': latest_warranty.phone if latest_warranty else None,
            'address': latest_warranty.address if latest_warranty else None
        }
        
        return jsonify({'user': user_info})
    except Exception as e:
        return jsonify({'user': None, 'error': str(e)})

@app.route('/api/user/warranties', methods=['GET'])
@user_required
def user_warranties():
    """Get all warranties for current user"""
    try:
        user = get_current_user()
        if not user:
            return jsonify({'error': 'Authentication required'}), 401
        
        warranties = Warranty.query.filter_by(user_id=user.id).order_by(Warranty.registered_at.desc()).all()
        
        return jsonify({
            'warranties': [
                {
                    'id': w.id,
                    'qr_token': w.serial.qr_token,
                    'product_model': w.serial.product_model,
                    'batch_id': w.serial.batch_id,
                    'purchase_date': w.purchase_date.isoformat() if w.purchase_date else None,
                    'registered_at': w.registered_at.isoformat(),
                    'status': w.status,
                    'expiry_date': w.get_warranty_expiry_date().isoformat() if w.get_warranty_expiry_date() else None
                }
                for w in warranties
            ]
        })
    
    except Exception as e:
        return jsonify({'error': f'Failed to get warranties: {str(e)}'}), 500

@app.route('/api/user/warranty/<int:warranty_id>', methods=['GET'])
@user_required
def user_warranty_detail(warranty_id):
    """Get warranty details for current user"""
    try:
        user = get_current_user()
        if not user:
            return jsonify({'error': 'Authentication required'}), 401
        
        warranty = Warranty.query.filter_by(id=warranty_id, user_id=user.id).first_or_404()
        
        expiry_date = warranty.get_warranty_expiry_date()
        
        return jsonify({
            'id': warranty.id,
            'qr_token': warranty.serial.qr_token,
            'product_model': warranty.serial.product_model,
            'batch_id': warranty.serial.batch_id,
            'serial_hash': warranty.serial.serial_hash[:16] + '...',
            'customer_name': warranty.customer_name,
            'email': warranty.email,
            'phone': warranty.phone,
            'address': warranty.address,
            'purchase_date': warranty.purchase_date.isoformat() if warranty.purchase_date else None,
            'registered_at': warranty.registered_at.isoformat(),
            'status': warranty.status,
            'expiry_date': expiry_date.isoformat() if expiry_date else None,
            'document_path': warranty.document_path
        })
    
    except Exception as e:
        return jsonify({'error': f'Failed to get warranty: {str(e)}'}), 500

@app.route('/api/documents/<path:filename>')
def serve_document(filename):
    """Serve warranty documents - accessible by user or admin"""
    try:
        user = get_current_user()
        admin = get_current_admin()
        
        if not user and not admin:
            return jsonify({'error': 'Authentication required'}), 401
        
        document_path = os.path.join(app.instance_path, 'warranty_docs', filename)
        
        # Verify document access
        if user:
            # User can only access their own documents
            warranty = Warranty.query.filter_by(document_path=f"warranty_docs/{filename}", user_id=user.id).first()
            if not warranty:
                return jsonify({'error': 'Access denied'}), 403
        elif admin:
            # Admin can access all documents - just verify it exists
            warranty = Warranty.query.filter_by(document_path=f"warranty_docs/{filename}").first()
            if not warranty:
                return jsonify({'error': 'Document not found'}), 404
        
        if not os.path.exists(document_path):
            return jsonify({'error': 'Document not found'}), 404
        
        return send_from_directory(os.path.join(app.instance_path, 'warranty_docs'), filename)
    
    except Exception as e:
        return jsonify({'error': f'Failed to serve document: {str(e)}'}), 500

# ============================================================================
# ADMIN ROUTES
# ============================================================================

@app.route('/api/login', methods=['POST'])
def smart_login():
    """Unified login endpoint - tries admin first, then user"""
    try:
        data = request.json
        username = data.get('username', '').strip() if data.get('username') else data.get('email', '').strip()
        password = data.get('password', '')
        
        if not username or not password:
            return jsonify({'error': 'Username/email and password required', 'type': None}), 400
        
        # Try admin login first
        admin = authenticate_admin(username, password)
        if admin:
            login_admin(admin)
            return jsonify({
                'success': True,
                'type': 'admin',
                'message': 'Admin login successful',
                'username': admin.username,
                'redirect': '/admin/dashboard'
            })
        
        # Try user login
        user = authenticate_user(username, password)
        if user:
            login_user(user)
            return jsonify({
                'success': True,
                'type': 'user',
                'message': 'User login successful',
                'email': user.email,
                'redirect': '/user/dashboard'
            })
        
        return jsonify({'error': 'Invalid credentials', 'type': None}), 401
    
    except Exception as e:
        return jsonify({'error': f'Login failed: {str(e)}', 'type': None}), 500

@app.route('/admin/login', methods=['POST'])
def admin_login():
    """Admin login endpoint"""
    try:
        data = request.json
        username = data.get('username', '').strip()
        password = data.get('password', '')
        
        if not username or not password:
            return jsonify({'error': 'Username and password required'}), 400
        
        admin = authenticate_admin(username, password)
        if not admin:
            return jsonify({'error': 'Invalid credentials'}), 401
        
        login_admin(admin)
        return jsonify({
            'success': True,
            'message': 'Login successful',
            'username': admin.username
        })
    
    except Exception as e:
        return jsonify({'error': f'Login failed: {str(e)}'}), 500

@app.route('/admin/logout', methods=['POST'])
@admin_required
def admin_logout():
    """Admin logout endpoint"""
    logout_admin()
    return jsonify({'success': True, 'message': 'Logged out successfully'})

@app.route('/admin/dashboard')
def admin_dashboard():
    """Serve admin dashboard HTML"""
    return send_from_directory('.', 'admin_dashboard.html')

@app.route('/admin/stats', methods=['GET'])
@admin_required
def admin_stats():
    """Get dashboard statistics"""
    try:
        total_serials = Serial.query.count()
        blocked_serials = Serial.query.filter_by(is_blocked=True).count()
        total_warranties = Warranty.query.count()
        pending_warranties = Warranty.query.filter_by(status='pending').count()
        approved_warranties = Warranty.query.filter_by(status='approved').count()
        rejected_warranties = Warranty.query.filter_by(status='rejected').count()
        
        # Recent audit logs (last 10)
        recent_logs = AuditLog.query.order_by(AuditLog.timestamp.desc()).limit(10).all()
        
        admin = get_current_admin()
        
        return jsonify({
            'total_serials': total_serials,
            'blocked_serials': blocked_serials,
            'total_warranties': total_warranties,
            'pending_warranties': pending_warranties,
            'approved_warranties': approved_warranties,
            'rejected_warranties': rejected_warranties,
            'admin_username': admin.username if admin else None,
            'recent_logs': [
                {
                    'id': log.id,
                    'action': log.action,
                    'details': log.details,
                    'timestamp': log.timestamp.isoformat(),
                    'admin_username': log.admin.username if log.admin else 'System'
                }
                for log in recent_logs
            ]
        })
    
    except Exception as e:
        return jsonify({'error': f'Failed to get stats: {str(e)}'}), 500

@app.route('/admin/import-csv', methods=['POST'])
@admin_required
def admin_import_csv():
    """Admin endpoint to import CSV/Excel file"""
    try:
        admin = get_current_admin()
        
        if 'file' not in request.files:
            return jsonify({'error': 'No file provided'}), 400
        
        file = request.files['file']
        if file.filename == '':
            return jsonify({'error': 'No file selected'}), 400
        
        if not allowed_file(file.filename):
            return jsonify({'error': 'Invalid file type. Only CSV and Excel files are allowed.'}), 400
        
        # Save file temporarily
        filename = secure_filename(file.filename)
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        
        # Import data
        result = import_csv_data(filepath)
        
        # Log import action
        AuditLog.log_action(
            admin_id=admin.id,
            action='IMPORT_CSV',
            details=f"File: {filename}, Successful: {result.successful}, Failed: {result.failed}, Duplicates: {result.duplicates}"
        )
        
        # Clean up file
        try:
            os.remove(filepath)
        except:
            pass
        
        return jsonify(result.to_dict())
    
    except Exception as e:
        return jsonify({'error': f'Import failed: {str(e)}'}), 500

@app.route('/admin/import-resellers', methods=['POST'])
@admin_required
def admin_import_resellers():
    """Admin endpoint to import reseller CSV/Excel file"""
    try:
        admin = get_current_admin()
        
        if 'file' not in request.files:
            return jsonify({'error': 'No file provided'}), 400
        
        file = request.files['file']
        if file.filename == '':
            return jsonify({'error': 'No file selected'}), 400
        
        if not allowed_file(file.filename):
            return jsonify({'error': 'Invalid file type. Only CSV and Excel files are allowed.'}), 400
        
        # Save file temporarily
        filename = secure_filename(file.filename)
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        
        # Import reseller data
        result = import_reseller_csv_data(filepath)
        
        # Log import action
        AuditLog.log_action(
            admin_id=admin.id,
            action='IMPORT_RESELLERS',
            details=f"File: {filename}, Successful: {result.successful}, Failed: {result.failed}, Duplicates: {result.duplicates}"
        )
        
        # Clean up temp file
        try:
            os.remove(filepath)
        except:
            pass
        
        # Return result - use 200 even if there were errors (partial success)
        return jsonify(result.to_dict()), 200
    
    except Exception as e:
        import traceback
        error_details = traceback.format_exc()
        print(f"Reseller import error: {error_details}")
        return jsonify({
            'error': f'Import failed: {str(e)}',
            'successful': 0,
            'failed': 1,
            'duplicates': 0,
            'errors': [f'Unexpected error: {str(e)}']
        }), 500

@app.route('/admin/serials/search', methods=['POST'])
@admin_required
def admin_search_serials():
    """Search serials by QR token, batch ID, or serial hash (partial) with paging"""
    try:
        data = request.json or {}
        qr_token = data.get('qr_token', '').strip() if data.get('qr_token') else None
        batch_id = data.get('batch_id', '').strip() if data.get('batch_id') else None
        serial_hash = data.get('serial_hash', '').strip() if data.get('serial_hash') else None
        page = data.get('page', 1)
        per_page = data.get('per_page', 100)
        
        # Ensure page and per_page are valid
        try:
            page = int(page)
            per_page = int(per_page)
            if page < 1:
                page = 1
            if per_page < 1 or per_page > 200:
                per_page = 100
        except (ValueError, TypeError):
            page = 1
            per_page = 100
        
        query = Serial.query
        
        # Apply filters
        if qr_token:
            query = query.filter(Serial.qr_token.like(f'%{qr_token}%'))
        if batch_id:
            query = query.filter(Serial.batch_id.like(f'%{batch_id}%'))
        if serial_hash:
            query = query.filter(Serial.serial_hash.like(f'%{serial_hash}%'))
        
        # Get total count before pagination
        total_count = query.count()
        
        # Apply pagination
        offset = (page - 1) * per_page
        serials = query.order_by(Serial.id.desc()).offset(offset).limit(per_page).all()
        
        # Calculate total pages
        total_pages = (total_count + per_page - 1) // per_page
        
        return jsonify({
            'serials': [
                {
                    'id': s.id,
                    'qr_token': s.qr_token,
                    'serial_hash': s.serial_hash[:16] + '...',  # Only show partial hash
                    'batch_id': s.batch_id,
                    'product_model': s.product_model,
                    'manufacture_date': s.manufacture_date.isoformat() if s.manufacture_date else None,
                    'warranty_years': s.warranty_years,
                    'is_blocked': s.is_blocked,
                    'has_warranty': s.warranty is not None,
                    'created_at': s.created_at.isoformat()
                }
                for s in serials
            ],
            'pagination': {
                'page': page,
                'per_page': per_page,
                'total': total_count,
                'total_pages': total_pages
            }
        })
    
    except Exception as e:
        return jsonify({'error': f'Search failed: {str(e)}'}), 500

@app.route('/admin/serials/<int:serial_id>/block', methods=['POST'])
@admin_required
def admin_block_serial(serial_id):
    """Block or unblock a serial"""
    try:
        admin = get_current_admin()
        data = request.json
        is_blocked = data.get('is_blocked', True)
        
        serial = Serial.query.get_or_404(serial_id)
        serial.is_blocked = is_blocked
        db.session.commit()
        
        # Log action
        action = 'BLOCK_SERIAL' if is_blocked else 'UNBLOCK_SERIAL'
        AuditLog.log_action(
            admin_id=admin.id,
            action=action,
            details=f"Serial ID: {serial_id}, QR Token: {serial.qr_token}"
        )
        
        return jsonify({
            'success': True,
            'message': f'Serial {"blocked" if is_blocked else "unblocked"} successfully'
        })
    
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': f'Operation failed: {str(e)}'}), 500

@app.route('/admin/warranties/search', methods=['POST'])
@admin_required
def admin_search_warranties():
    """Search warranties by email or QR token with paging - defaults to all warranties"""
    try:
        data = request.json or {}
        email = data.get('email', '').strip() if data.get('email') else None
        qr_token = data.get('qr_token', '').strip() if data.get('qr_token') else None
        status = data.get('status', '').strip() if data.get('status') else None
        page = data.get('page', 1)
        per_page = data.get('per_page', 100)
        
        # Ensure page and per_page are valid
        try:
            page = int(page)
            per_page = int(per_page)
            if page < 1:
                page = 1
            if per_page < 1 or per_page > 200:
                per_page = 100
        except (ValueError, TypeError):
            page = 1
            per_page = 100
        
        query = Warranty.query
        
        # Apply filters
        if email:
            query = query.filter(Warranty.email.like(f'%{email}%'))
        if qr_token:
            serial = Serial.find_by_qr_token(qr_token)
            if serial:
                query = query.filter_by(serial_id=serial.id)
            else:
                return jsonify({'warranties': [], 'pagination': {'page': page, 'per_page': per_page, 'total': 0, 'total_pages': 0}})
        if status and status != 'all':
            query = query.filter(Warranty.status == status)
        
        # Get total count before pagination
        total_count = query.count()
        
        # Apply pagination
        offset = (page - 1) * per_page
        warranties = query.order_by(Warranty.registered_at.desc()).offset(offset).limit(per_page).all()
        
        # Calculate total pages
        total_pages = (total_count + per_page - 1) // per_page
        
        return jsonify({
            'warranties': [
                {
                    'id': w.id,
                    'serial_id': w.serial_id,
                    'qr_token': w.serial.qr_token,
                    'product_model': w.serial.product_model,
                    'customer_name': w.customer_name,
                    'email': w.email,
                    'phone': w.phone,
                    'address': w.address,
                    'purchase_date': w.purchase_date.isoformat() if w.purchase_date else None,
                    'registered_at': w.registered_at.isoformat(),
                    'status': w.status,
                    'expiry_date': w.get_warranty_expiry_date().isoformat() if w.get_warranty_expiry_date() else None,
                    'document_path': w.document_path
                }
                for w in warranties
            ],
            'pagination': {
                'page': page,
                'per_page': per_page,
                'total': total_count,
                'total_pages': total_pages
            }
        })
    
    except Exception as e:
        return jsonify({'error': f'Search failed: {str(e)}'}), 500

@app.route('/admin/warranties/<int:warranty_id>', methods=['GET'])
@admin_required
def admin_warranty_detail(warranty_id):
    """Get full warranty details"""
    try:
        warranty = Warranty.query.get_or_404(warranty_id)
        expiry_date = warranty.get_warranty_expiry_date()
        
        return jsonify({
            'id': warranty.id,
            'serial_id': warranty.serial_id,
            'qr_token': warranty.serial.qr_token,
            'serial_hash': warranty.serial.serial_hash,
            'product_model': warranty.serial.product_model,
            'batch_id': warranty.serial.batch_id,
            'manufacture_date': warranty.serial.manufacture_date.isoformat() if warranty.serial.manufacture_date else None,
            'warranty_years': warranty.serial.warranty_years,
            'customer_name': warranty.customer_name,
            'email': warranty.email,
            'phone': warranty.phone,
            'address': warranty.address,
            'purchase_date': warranty.purchase_date.isoformat() if warranty.purchase_date else None,
            'registered_at': warranty.registered_at.isoformat(),
            'status': warranty.status,
            'expiry_date': expiry_date.isoformat() if expiry_date else None,
            'document_path': warranty.document_path,
            'reseller_id': warranty.reseller_id,
            'reseller_name': warranty.reseller.name if warranty.reseller else None,
            'reseller_location': warranty.reseller.location if warranty.reseller else None
        })
    
    except Exception as e:
        return jsonify({'error': f'Failed to get warranty: {str(e)}'}), 500

@app.route('/admin/warranties/<int:warranty_id>/status', methods=['POST'])
@admin_required
def admin_update_warranty_status(warranty_id):
    """Update warranty status"""
    try:
        admin = get_current_admin()
        data = request.json
        status = data.get('status', '').strip().lower()
        
        if status not in ['pending', 'approved', 'rejected']:
            return jsonify({'error': 'Invalid status. Must be pending, approved, or rejected'}), 400
        
        warranty = Warranty.query.get_or_404(warranty_id)
        old_status = warranty.status
        warranty.status = status
        db.session.commit()
        
        # Log action
        AuditLog.log_action(
            admin_id=admin.id,
            action='UPDATE_WARRANTY_STATUS',
            details=f"Warranty ID: {warranty_id}, Changed from {old_status} to {status}"
        )
        
        return jsonify({
            'success': True,
            'message': f'Warranty status updated to {status}'
        })
    
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': f'Operation failed: {str(e)}'}), 500

@app.route('/admin/export/serials', methods=['GET'])
@admin_required
def admin_export_serials():
    """Export serials to CSV"""
    try:
        import csv
        from io import StringIO
        
        serials = Serial.query.all()
        
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(['ID', 'QR Token', 'Serial Hash', 'Batch ID', 'Product Model', 'Manufacture Date', 'Is Blocked', 'Created At'])
        
        for s in serials:
            writer.writerow([
                s.id,
                s.qr_token,
                s.serial_hash,
                s.batch_id,
                s.product_model,
                s.manufacture_date.isoformat() if s.manufacture_date else '',
                s.is_blocked,
                s.created_at.isoformat()
            ])
        
        from flask import Response
        return Response(
            output.getvalue(),
            mimetype='text/csv',
            headers={'Content-Disposition': 'attachment; filename=serials_export.csv'}
        )
    
    except Exception as e:
        return jsonify({'error': f'Export failed: {str(e)}'}), 500

@app.route('/admin/export/warranties', methods=['GET'])
@admin_required
def admin_export_warranties():
    """Export warranties to CSV"""
    try:
        import csv
        from io import StringIO
        
        warranties = Warranty.query.all()
        
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(['ID', 'Serial ID', 'QR Token', 'Customer Name', 'Email', 'Phone', 'Address', 'Purchase Date', 'Registered At'])
        
        for w in warranties:
            writer.writerow([
                w.id,
                w.serial_id,
                w.serial.qr_token,
                w.customer_name,
                w.email,
                w.phone,
                w.address,
                w.purchase_date.isoformat() if w.purchase_date else '',
                w.registered_at.isoformat()
            ])
        
        from flask import Response
        return Response(
            output.getvalue(),
            mimetype='text/csv',
            headers={'Content-Disposition': 'attachment; filename=warranties_export.csv'}
        )
    
    except Exception as e:
        return jsonify({'error': f'Export failed: {str(e)}'}), 500

@app.route('/admin/resellers', methods=['GET'])
@admin_required
def admin_list_resellers():
    """Get all resellers"""
    try:
        resellers = Reseller.query.filter_by(is_active=True).order_by(Reseller.name).all()
        return jsonify({
            'resellers': [
                {
                    'id': r.id,
                    'name': r.name,
                    'location': r.location,
                    'contact_number': r.contact_number,
                    'address': r.address,
                    'created_at': r.created_at.isoformat()
                }
                for r in resellers
            ]
        })
    except Exception as e:
        return jsonify({'error': f'Failed to get resellers: {str(e)}'}), 500

@app.route('/api/resellers', methods=['GET'])
def get_resellers():
    """Public API to get active resellers for dropdown"""
    try:
        resellers = Reseller.query.filter_by(is_active=True).order_by(Reseller.name).all()
        return jsonify({
            'resellers': [
                {
                    'id': r.id,
                    'name': r.name,
                    'location': r.location
                }
                for r in resellers
            ]
        })
    except Exception as e:
        return jsonify({'error': f'Failed to get resellers: {str(e)}'}), 500

@app.route('/admin/resellers', methods=['POST'])
@admin_required
def admin_create_reseller():
    """Create a new reseller"""
    try:
        admin = get_current_admin()
        data = request.json
        
        name = data.get('name', '').strip()
        location = data.get('location', '').strip()
        contact_number = data.get('contact_number', '').strip()
        address = data.get('address', '').strip()
        
        if not all([name, location, contact_number, address]):
            return jsonify({'error': 'All fields are required'}), 400
        
        reseller = Reseller(
            name=name,
            location=location,
            contact_number=contact_number,
            address=address
        )
        
        db.session.add(reseller)
        db.session.commit()
        
        # Log action
        AuditLog.log_action(
            admin_id=admin.id,
            action='CREATE_RESELLER',
            details=f"Reseller: {name}, Location: {location}"
        )
        
        return jsonify({
            'success': True,
            'message': 'Reseller created successfully',
            'reseller': {
                'id': reseller.id,
                'name': reseller.name,
                'location': reseller.location,
                'contact_number': reseller.contact_number,
                'address': reseller.address
            }
        })
    
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': f'Failed to create reseller: {str(e)}'}), 500

@app.route('/admin/resellers/<int:reseller_id>', methods=['PUT'])
@admin_required
def admin_update_reseller(reseller_id):
    """Update a reseller"""
    try:
        admin = get_current_admin()
        data = request.json
        
        reseller = Reseller.query.get_or_404(reseller_id)
        
        if 'name' in data:
            reseller.name = data['name'].strip()
        if 'location' in data:
            reseller.location = data['location'].strip()
        if 'contact_number' in data:
            reseller.contact_number = data['contact_number'].strip()
        if 'address' in data:
            reseller.address = data['address'].strip()
        if 'is_active' in data:
            reseller.is_active = bool(data['is_active'])
        
        db.session.commit()
        
        # Log action
        AuditLog.log_action(
            admin_id=admin.id,
            action='UPDATE_RESELLER',
            details=f"Reseller ID: {reseller_id}, Name: {reseller.name}"
        )
        
        return jsonify({
            'success': True,
            'message': 'Reseller updated successfully',
            'reseller': {
                'id': reseller.id,
                'name': reseller.name,
                'location': reseller.location,
                'contact_number': reseller.contact_number,
                'address': reseller.address,
                'is_active': reseller.is_active
            }
        })
    
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': f'Failed to update reseller: {str(e)}'}), 500

@app.route('/admin/resellers/<int:reseller_id>', methods=['DELETE'])
@admin_required
def admin_delete_reseller(reseller_id):
    """Delete (deactivate) a reseller"""
    try:
        admin = get_current_admin()
        reseller = Reseller.query.get_or_404(reseller_id)
        
        # Soft delete - just mark as inactive
        reseller.is_active = False
        db.session.commit()
        
        # Log action
        AuditLog.log_action(
            admin_id=admin.id,
            action='DELETE_RESELLER',
            details=f"Reseller ID: {reseller_id}, Name: {reseller.name}"
        )
        
        return jsonify({
            'success': True,
            'message': 'Reseller deactivated successfully'
        })
    
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': f'Failed to delete reseller: {str(e)}'}), 500

@app.route('/admin/export/audit-log', methods=['GET'])
@admin_required
def admin_export_audit_log():
    """Export audit log to CSV"""
    try:
        import csv
        from io import StringIO
        
        logs = AuditLog.query.order_by(AuditLog.timestamp.desc()).all()
        
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(['ID', 'Admin ID', 'Admin Username', 'Action', 'Details', 'Timestamp'])
        
        for log in logs:
            writer.writerow([
                log.id,
                log.admin_id or '',
                log.admin.username if log.admin else 'System',
                log.action,
                log.details or '',
                log.timestamp.isoformat()
            ])
        
        from flask import Response
        return Response(
            output.getvalue(),
            mimetype='text/csv',
            headers={'Content-Disposition': 'attachment; filename=audit_log_export.csv'}
        )
    
    except Exception as e:
        return jsonify({'error': f'Export failed: {str(e)}'}), 500

if __name__ == '__main__':
    # Create default admin user if none exists (for initial setup)
    with app.app_context():
        if AdminUser.query.count() == 0:
            try:
                default_username = os.environ.get('ADMIN_USERNAME', 'admin')
                default_password = os.environ.get('ADMIN_PASSWORD', 'admin123')
                create_admin_user(default_username, default_password)
                print(f"Created default admin user: {default_username}")
            except Exception as e:
                print(f"Could not create default admin: {e}")
    
    app.run(debug=True)
