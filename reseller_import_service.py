"""CSV/Excel import service for resellers"""
import pandas as pd
from datetime import datetime
from typing import Dict, List, Tuple
from models import Reseller, db

REQUIRED_COLUMNS = ['name', 'location', 'contact_number', 'address']

class ResellerImportResult:
    """Result of reseller CSV import operation"""
    def __init__(self):
        self.successful = 0
        self.failed = 0
        self.duplicates = 0
        self.errors: List[str] = []
    
    def to_dict(self):
        return {
            'successful': self.successful,
            'failed': self.failed,
            'duplicates': self.duplicates,
            'errors': self.errors
        }

def parse_reseller_csv_file(file_path: str) -> Tuple[pd.DataFrame, List[str]]:
    """Parse CSV or Excel file and return DataFrame with errors"""
    errors = []
    
    try:
        # Try Excel first
        if file_path.endswith(('.xlsx', '.xls')):
            df = pd.read_excel(file_path)
        else:
            # Assume CSV - try different encodings
            try:
                df = pd.read_csv(file_path, encoding='utf-8')
            except UnicodeDecodeError:
                try:
                    df = pd.read_csv(file_path, encoding='utf-8-sig')  # Handle BOM
                except UnicodeDecodeError:
                    df = pd.read_csv(file_path, encoding='latin-1')  # Fallback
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

def validate_reseller_row(row: pd.Series, row_index: int) -> Tuple[bool, Dict, List[str]]:
    """Validate a single row of reseller data"""
    errors = []
    validated_data = {}
    
    # Validate name
    name = str(row['name']).strip() if pd.notna(row['name']) else ''
    if not name or len(name) < 2:
        errors.append(f"Row {row_index + 1}: Name must be at least 2 characters")
    else:
        validated_data['name'] = name
    
    # Validate location
    location = str(row['location']).strip() if pd.notna(row['location']) else ''
    if not location or len(location) < 2:
        errors.append(f"Row {row_index + 1}: Location must be at least 2 characters")
    else:
        validated_data['location'] = location
    
    # Validate contact number
    contact_number = str(row['contact_number']).strip() if pd.notna(row['contact_number']) else ''
    if not contact_number or len(contact_number) < 5:
        errors.append(f"Row {row_index + 1}: Contact number must be at least 5 characters")
    else:
        validated_data['contact_number'] = contact_number
    
    # Validate address
    address = str(row['address']).strip() if pd.notna(row['address']) else ''
    if not address or len(address) < 5:
        errors.append(f"Row {row_index + 1}: Address must be at least 5 characters")
    else:
        validated_data['address'] = address
    
    is_valid = len(errors) == 0
    return is_valid, validated_data, errors

def check_reseller_duplicates(validated_data: Dict) -> Tuple[bool, List[str]]:
    """Check if reseller already exists in database"""
    errors = []
    is_duplicate = False
    
    # Check for duplicate name and location combination
    existing_reseller = Reseller.query.filter_by(
        name=validated_data['name'],
        location=validated_data['location'],
        is_active=True
    ).first()
    
    if existing_reseller:
        errors.append(f"Reseller with name '{validated_data['name']}' in location '{validated_data['location']}' already exists")
        is_duplicate = True
    
    return is_duplicate, errors

def import_reseller_csv_data(file_path: str) -> ResellerImportResult:
    """Import reseller CSV/Excel data into database with validation"""
    result = ResellerImportResult()
    
    try:
        # Parse file
        df, parse_errors = parse_reseller_csv_file(file_path)
        if df is None:
            result.errors.extend(parse_errors)
            result.failed = len(parse_errors)
            return result
        
        # Check if DataFrame is empty
        if df.empty:
            result.errors.append("CSV file is empty")
            result.failed = 1
            return result
        
        # Track duplicates within the file itself
        seen_combinations = set()
        
        # Process each row
        for index, row in df.iterrows():
            # Skip empty rows
            if row.isna().all():
                continue
            
            # Validate row
            is_valid, validated_data, row_errors = validate_reseller_row(row, index)
            
            if not is_valid:
                result.failed += 1
                result.errors.extend(row_errors)
                continue
            
            # Check for duplicates within file
            combination_key = f"{validated_data['name']}|{validated_data['location']}"
            if combination_key in seen_combinations:
                result.duplicates += 1
                result.errors.append(f"Row {index + 1}: Duplicate reseller (name + location)")
                continue
            
            seen_combinations.add(combination_key)
            
            # Check for duplicates in database
            is_db_duplicate, db_errors = check_reseller_duplicates(validated_data)
            if is_db_duplicate:
                result.duplicates += 1
                result.errors.extend(db_errors)
                continue
            
            # All validations passed - create reseller record
            try:
                new_reseller = Reseller(
                    name=validated_data['name'],
                    location=validated_data['location'],
                    contact_number=validated_data['contact_number'],
                    address=validated_data['address'],
                    is_active=True
                )
                
                db.session.add(new_reseller)
                result.successful += 1
                
            except Exception as e:
                result.failed += 1
                result.errors.append(f"Row {index + 1}: Failed to create reseller - {str(e)}")
        
        # Commit all successful imports
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            result.errors.append(f"Database commit failed: {str(e)}")
            result.failed += result.successful
            result.successful = 0
    
    except Exception as e:
        # Catch any unexpected errors
        result.errors.append(f"Unexpected error during import: {str(e)}")
        result.failed += result.successful
        result.successful = 0
        try:
            db.session.rollback()
        except:
            pass
    
    return result

