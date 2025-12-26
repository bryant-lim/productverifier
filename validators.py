"""Validation functions for CSV data and API inputs"""
from datetime import datetime
from typing import Tuple, Optional
import re

def validate_serial_number(serial: str) -> Tuple[bool, str]:
    """Validate serial number format"""
    if not serial or not isinstance(serial, str):
        return False, "Serial number must be a non-empty string"
    
    serial = serial.strip()
    if len(serial) < 3:
        return False, "Serial number must be at least 3 characters"
    
    if len(serial) > 100:
        return False, "Serial number must be less than 100 characters"
    
    return True, serial

def validate_qr_token(qr_token: str) -> Tuple[bool, str]:
    """Validate QR token format"""
    if not qr_token or not isinstance(qr_token, str):
        return False, "QR token must be a non-empty string"
    
    qr_token = qr_token.strip()
    if len(qr_token) < 3:
        return False, "QR token must be at least 3 characters"
    
    if len(qr_token) > 255:
        return False, "QR token must be less than 255 characters"
    
    return True, qr_token

def validate_batch_id(batch_id: str) -> Tuple[bool, str]:
    """Validate batch ID format"""
    if not batch_id or not isinstance(batch_id, str):
        return False, "Batch ID must be a non-empty string"
    
    batch_id = batch_id.strip()
    if len(batch_id) < 1:
        return False, "Batch ID cannot be empty"
    
    if len(batch_id) > 255:
        return False, "Batch ID must be less than 255 characters"
    
    return True, batch_id

def validate_product_model(product_model: str) -> Tuple[bool, str]:
    """Validate product model format"""
    if not product_model or not isinstance(product_model, str):
        return False, "Product model must be a non-empty string"
    
    product_model = product_model.strip()
    if len(product_model) < 1:
        return False, "Product model cannot be empty"
    
    if len(product_model) > 255:
        return False, "Product model must be less than 255 characters"
    
    return True, product_model

def validate_date(date_str: str) -> Tuple[bool, Optional[datetime]]:
    """Validate and parse date string"""
    if not date_str or not isinstance(date_str, str):
        return False, None
    
    date_str = date_str.strip()
    
    # Try common date formats
    date_formats = [
        '%Y-%m-%d',
        '%Y/%m/%d',
        '%d-%m-%Y',
        '%d/%m/%Y',
        '%m-%d-%Y',
        '%m/%d/%Y',
    ]
    
    for fmt in date_formats:
        try:
            parsed_date = datetime.strptime(date_str, fmt).date()
            return True, parsed_date
        except ValueError:
            continue
    
    return False, None

def validate_email(email: str) -> Tuple[bool, str]:
    """Validate email format"""
    if not email or not isinstance(email, str):
        return False, "Email must be a non-empty string"
    
    email = email.strip().lower()
    
    # Basic email regex
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    if not re.match(pattern, email):
        return False, "Invalid email format"
    
    if len(email) > 255:
        return False, "Email must be less than 255 characters"
    
    return True, email

def validate_phone(phone: str) -> Tuple[bool, str]:
    """Validate phone number format"""
    if not phone or not isinstance(phone, str):
        return False, "Phone must be a non-empty string"
    
    phone = phone.strip()
    
    # Remove common separators
    phone_clean = re.sub(r'[\s\-\(\)]', '', phone)
    
    # Check if it's all digits (with optional + prefix)
    if phone_clean.startswith('+'):
        phone_clean = phone_clean[1:]
    
    if not phone_clean.isdigit():
        return False, "Phone number must contain only digits and optional separators"
    
    if len(phone_clean) < 7:
        return False, "Phone number must be at least 7 digits"
    
    if len(phone_clean) > 15:
        return False, "Phone number must be less than 15 digits"
    
    return True, phone

def validate_customer_name(name: str) -> Tuple[bool, str]:
    """Validate customer name"""
    if not name or not isinstance(name, str):
        return False, "Name must be a non-empty string"
    
    name = name.strip()
    if len(name) < 2:
        return False, "Name must be at least 2 characters"
    
    if len(name) > 255:
        return False, "Name must be less than 255 characters"
    
    return True, name

def validate_address(address: str) -> Tuple[bool, str]:
    """Validate address"""
    if not address or not isinstance(address, str):
        return False, "Address must be a non-empty string"
    
    address = address.strip()
    if len(address) < 5:
        return False, "Address must be at least 5 characters"
    
    if len(address) > 1000:
        return False, "Address must be less than 1000 characters"
    
    return True, address

