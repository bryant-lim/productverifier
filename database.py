"""Database setup and connection management"""
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
import os
import sqlite3

db = SQLAlchemy()

def migrate_database(database_path: str):
    """Migrate existing database to add new columns"""
    try:
        conn = sqlite3.connect(database_path)
        cursor = conn.cursor()
        
        # Check if serials table exists before checking columns
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='serials'")
        serials_table_exists = cursor.fetchone() is not None
        
        columns = []
        if serials_table_exists:
            cursor.execute("PRAGMA table_info(serials)")
            columns = [column[1] for column in cursor.fetchall()]
        
        if serials_table_exists and 'warranty_years' not in columns:
            cursor.execute("ALTER TABLE serials ADD COLUMN warranty_years INTEGER DEFAULT 1")
            print("Added warranty_years column to serials table")
        
        # Check if users table exists
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'")
        if not cursor.fetchone():
            cursor.execute("""
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY,
                    email VARCHAR(255) UNIQUE NOT NULL,
                    password_hash VARCHAR(255) NOT NULL,
                    created_at DATETIME NOT NULL
                )
            """)
            cursor.execute("CREATE INDEX ix_users_email ON users(email)")
            print("Created users table")
        
        # Check if resellers table exists
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='resellers'")
        if not cursor.fetchone():
            cursor.execute("""
                CREATE TABLE resellers (
                    id INTEGER PRIMARY KEY,
                    name VARCHAR(255) NOT NULL,
                    location VARCHAR(255) NOT NULL,
                    contact_number VARCHAR(50) NOT NULL,
                    address TEXT NOT NULL,
                    created_at DATETIME NOT NULL,
                    is_active BOOLEAN NOT NULL DEFAULT 1
                )
            """)
            print("Created resellers table")
        
        # Check if warranties table exists before checking columns
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='warranties'")
        warranties_table_exists = cursor.fetchone() is not None
        
        warranty_columns = []
        if warranties_table_exists:
            cursor.execute("PRAGMA table_info(warranties)")
            warranty_columns = [column[1] for column in cursor.fetchall()]
        
        if warranties_table_exists and 'user_id' not in warranty_columns:
            # Add as nullable first for existing records
            cursor.execute("ALTER TABLE warranties ADD COLUMN user_id INTEGER")
            # Only create index if there are rows, otherwise it might fail
            cursor.execute("SELECT COUNT(*) FROM warranties")
            if cursor.fetchone()[0] > 0:
                # For existing warranties, we can't set user_id - they'll remain NULL
                # This is okay since we're migrating
                pass
            try:
                cursor.execute("CREATE INDEX IF NOT EXISTS ix_warranties_user_id ON warranties(user_id)")
            except:
                pass  # Index might already exist
            print("Added user_id column to warranties table")
        
        if warranties_table_exists and 'document_path' not in warranty_columns:
            cursor.execute("ALTER TABLE warranties ADD COLUMN document_path VARCHAR(500)")
            print("Added document_path column to warranties table")
        
        if warranties_table_exists and 'status' not in warranty_columns:
            cursor.execute("ALTER TABLE warranties ADD COLUMN status VARCHAR(50) DEFAULT 'pending'")
            print("Added status column to warranties table")
        
        if warranties_table_exists and 'reseller_id' not in warranty_columns:
            cursor.execute("ALTER TABLE warranties ADD COLUMN reseller_id INTEGER")
            print("Added reseller_id column to warranties table")
        
        conn.commit()
        conn.close()
        
    except Exception as e:
        print(f"Migration error (may be expected if schema is already updated): {e}")

def init_db(app: Flask):
    """Initialize database with Flask app"""
    # Configure database path
    instance_path = os.path.join(app.instance_path)
    os.makedirs(instance_path, exist_ok=True)
    
    database_path = os.path.join(instance_path, 'database.db')
    app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{database_path}'
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    
    db.init_app(app)
    
    with app.app_context():
        # Run migrations before creating tables
        if os.path.exists(database_path):
            migrate_database(database_path)
        
        db.create_all()
    
    return db

