"""CSV/Excel import service with validation"""
import pandas as pd
from datetime import datetime
from typing import Dict, List, Tuple
from models import Serial, hash_serial, db
from validators import (
    validate_serial_number, validate_qr_token, validate_batch_id,
    validate_product_model, validate_date
)

REQUIRED_COLUMNS = ['serial_number', 'batch_id', 'product_model', 'manufacture_date', 'qr_token']

class ImportResult:
    """Result of CSV import operation"""
    def __init__(self):
        self.successful = 0
        self.failed = 0
        self.duplicates = 0
        self.errors: List[str] = []
        self.duplicate_serials: List[str] = []
        self.duplicate_qr_tokens: List[str] = []
    
    def to_dict(self):
        return {
            'successful': self.successful,
            'failed': self.failed,
            'duplicates': self.duplicates,
            'errors': self.errors,
            'duplicate_serials': self.duplicate_serials,
            'duplicate_qr_tokens': self.duplicate_qr_tokens
        }

def parse_csv_file(file_path: str) -> Tuple[pd.DataFrame, List[str]]:
    """Parse CSV or Excel file and return DataFrame with errors"""
    errors = []
    
    try:
        # Try Excel first
        if file_path.endswith(('.xlsx', '.xls')):
            df = pd.read_excel(file_path)
        else:
            # Assume CSV
            df = pd.read_csv(file_path)
    except Exception as e:
        errors.append(f"Failed to parse file: {str(e)}")
        return None, errors
    
    # Normalize column names (strip whitespace, lowercase)
    df.columns = df.columns.str.strip().str.lower()
    
    # Check for required columns
    missing_columns = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing_columns:
        errors.append(f"Missing required columns: {', '.join(missing_columns)}")
        return None, errors
    
    return df, errors

def validate_row(row: pd.Series, row_index: int) -> Tuple[bool, Dict, List[str]]:
    """Validate a single row of data"""
    errors = []
    validated_data = {}
    
    # Validate serial number
    serial = str(row['serial_number']) if pd.notna(row['serial_number']) else ''
    is_valid, result = validate_serial_number(serial)
    if not is_valid:
        errors.append(f"Row {row_index + 1}: {result}")
    else:
        validated_data['serial_number'] = result
    
    # Validate QR token
    qr_token = str(row['qr_token']) if pd.notna(row['qr_token']) else ''
    is_valid, result = validate_qr_token(qr_token)
    if not is_valid:
        errors.append(f"Row {row_index + 1}: QR token - {result}")
    else:
        validated_data['qr_token'] = result
    
    # Validate batch ID
    batch_id = str(row['batch_id']) if pd.notna(row['batch_id']) else ''
    is_valid, result = validate_batch_id(batch_id)
    if not is_valid:
        errors.append(f"Row {row_index + 1}: Batch ID - {result}")
    else:
        validated_data['batch_id'] = result
    
    # Validate product model
    product_model = str(row['product_model']) if pd.notna(row['product_model']) else ''
    is_valid, result = validate_product_model(product_model)
    if not is_valid:
        errors.append(f"Row {row_index + 1}: Product model - {result}")
    else:
        validated_data['product_model'] = result
    
    # Validate manufacture date
    manufacture_date = str(row['manufacture_date']) if pd.notna(row['manufacture_date']) else ''
    is_valid, result = validate_date(manufacture_date)
    if not is_valid:
        errors.append(f"Row {row_index + 1}: Manufacture date - {result if isinstance(result, str) else 'Invalid date format'}")
    else:
        validated_data['manufacture_date'] = result
    
    # Optional warranty_years field
    if 'warranty_years' in row and pd.notna(row['warranty_years']):
        try:
            warranty_years = int(float(row['warranty_years']))
            if warranty_years > 0:
                validated_data['warranty_years'] = warranty_years
        except (ValueError, TypeError):
            pass  # Ignore invalid warranty_years, will use default
    
    return len(errors) == 0, validated_data, errors

def check_duplicates(validated_data: Dict) -> Tuple[bool, List[str]]:
    """Check for duplicate serials and QR tokens in database"""
    errors = []
    is_duplicate = False
    
    # Check for duplicate serial hash
    serial_hash = hash_serial(validated_data['serial_number'])
    existing_serial = Serial.find_by_hash(serial_hash)
    if existing_serial:
        errors.append(f"Serial number already exists (row may be duplicate)")
        is_duplicate = True
    
    # Check for duplicate QR token
    existing_qr = Serial.find_by_qr_token(validated_data['qr_token'])
    if existing_qr:
        errors.append(f"QR token already exists: {validated_data['qr_token']}")
        is_duplicate = True
    
    return is_duplicate, errors

def import_csv_data(file_path: str) -> ImportResult:
    """Import CSV/Excel data into database with validation"""
    result = ImportResult()
    
    # Parse file
    df, parse_errors = parse_csv_file(file_path)
    if df is None:
        result.errors.extend(parse_errors)
        result.failed = len(parse_errors)
        return result
    
    # Track duplicates within the file itself
    seen_serials = set()
    seen_qr_tokens = set()
    
    # Process each row
    for index, row in df.iterrows():
        # Skip empty rows
        if row.isna().all():
            continue
        
        # Validate row
        is_valid, validated_data, row_errors = validate_row(row, index)
        
        if not is_valid:
            result.failed += 1
            result.errors.extend(row_errors)
            continue
        
        # Check for duplicates within file
        serial_hash = hash_serial(validated_data['serial_number'])
        if serial_hash in seen_serials:
            result.duplicates += 1
            result.duplicate_serials.append(f"Row {index + 1}: Serial number duplicate")
            continue
        
        if validated_data['qr_token'] in seen_qr_tokens:
            result.duplicates += 1
            result.duplicate_qr_tokens.append(f"Row {index + 1}: QR token duplicate")
            continue
        
        # Check for duplicates in database
        is_db_duplicate, db_errors = check_duplicates(validated_data)
        if is_db_duplicate:
            result.duplicates += 1
            result.errors.extend(db_errors)
            continue
        
        # All validations passed - create serial record
        try:
            serial_hash = hash_serial(validated_data['serial_number'])
            # Get warranty_years from CSV if available, default to 1
            warranty_years = 1
            if 'warranty_years' in validated_data:
                try:
                    warranty_years = int(validated_data['warranty_years'])
                    if warranty_years < 1:
                        warranty_years = 1
                except (ValueError, TypeError):
                    warranty_years = 1
            
            new_serial = Serial(
                serial_hash=serial_hash,
                qr_token=validated_data['qr_token'],
                batch_id=validated_data['batch_id'],
                product_model=validated_data['product_model'],
                manufacture_date=validated_data['manufacture_date'],
                warranty_years=warranty_years
            )
            
            db.session.add(new_serial)
            db.session.commit()
            
            result.successful += 1
            seen_serials.add(serial_hash)
            seen_qr_tokens.add(validated_data['qr_token'])
            
        except Exception as e:
            db.session.rollback()
            result.failed += 1
            result.errors.append(f"Row {index + 1}: Database error - {str(e)}")
    
    return result

